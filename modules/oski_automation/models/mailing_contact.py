from datetime import timedelta, timezone
from urllib.parse import quote

from markupsafe import Markup

from odoo import api, fields, models

from .automation_sequence import PARIS
from .mailing_mailing import SAMPLE_CTX

JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre")
SAMPLE_CODE = 'OSK-EXEMPLE'


def format_deadline_fr(dt):
    """« lundi 15 décembre à 10 h » (heure de Paris), depuis de l'UTC naïf."""
    if not dt:
        return ''
    local = dt.replace(tzinfo=timezone.utc).astimezone(PARIS)
    heure = '%s h' % local.hour if not local.minute else '%s h %02d' % (local.hour, local.minute)
    return '%s %s %s à %s' % (JOURS[local.weekday()], local.day, MOIS[local.month - 1], heure)


def format_price_fr(amount):
    """« 41,30 € », ou « 59 € » pour un prix rond."""
    amount = round(amount, 2)
    text = '%d' % amount if amount == int(amount) else ('%.2f' % amount).replace('.', ',')
    return text + '\u00a0€'


class MailingContact(models.Model):
    _inherit = 'mailing.contact'

    # Champs dynamiques des courriels d'automatisation, insérables depuis
    # l'éditeur de mailing : {{ object.oski_welcome_code }}, etc.
    oski_welcome_code = fields.Char(compute='_compute_oski_welcome', string="Code de bienvenue")
    oski_welcome_deadline_fmt = fields.Char(compute='_compute_oski_welcome', string="Échéance de l'offre (texte)")
    oski_welcome_url = fields.Char(compute='_compute_oski_welcome', string="Lien qui applique le code")
    oski_welcome_percent = fields.Integer(compute='_compute_oski_welcome', string="Remise de bienvenue (%)")
    oski_welcome_prices = fields.Html(
        compute='_compute_oski_welcome_prices', sanitize=False, string="Tableau des prix remisés")
    oski_welcome_pack_price = fields.Char(
        compute='_compute_oski_welcome_prices', string="Prix remisé du pack")
    oski_welcome_pack_regular = fields.Char(
        compute='_compute_oski_welcome_prices', string="Prix boutique du pack")

    @api.model
    def _oski_welcome_price_rows(self, limit=4):
        """Premiers livres de la boutique (ordre du site) : (produit, prix, prix remisé).

        Le prix de départ est celui réellement payé (oski_price_launch), pas le
        prix régulier barré : le code s'applique sur le prix du panier.
        """
        # sudo : catalogue publié uniquement, lu par le cron et l'aperçu Marketing.
        products = self.env['product.template'].sudo().search(
            [('ebook_ids', '!=', False), ('is_published', '=', True), ('sale_ok', '=', True)],
            order='website_sequence, id')
        factor = (100 - self.env['oski.welcome.offer'].sudo()._welcome_percent()) / 100.0
        now = fields.Datetime.now()
        rows = []
        for product in products:
            price = product.oski_price_launch or product.oski_price_regular
            if product.oski_launch_deadline and product.oski_launch_deadline < now:
                price = product.oski_price_regular
            if price:
                rows.append((product, price, round(price * factor, 2)))
        return rows[:limit]

    def _compute_oski_welcome_prices(self):
        rows = self._oski_welcome_price_rows()
        cell = 'padding: 11px 12px; border-bottom: 1px solid #eeeeee;'
        table = Markup('')
        if rows:
            table = Markup(
                '<table width="100%%" cellpadding="0" cellspacing="0" '
                'style="width: 100%%; border-collapse: collapse; font-size: 14px;">%s</table>'
            ) % Markup('').join(Markup(
                '<tr><td style="%s color: #21112e;">%s</td>'
                '<td style="%s text-align: right; white-space: nowrap; color: #6b6577; '
                'text-decoration: line-through;">%s</td>'
                '<td style="%s text-align: right; white-space: nowrap; color: #714b67; '
                'font-weight: bold;">%s</td></tr>'
            ) % (cell, product.name.replace(' (ebook)', ''), cell, format_price_fr(price),
                 cell, format_price_fr(reduced)) for product, price, reduced in rows)
        pack = next((row for row in rows if row[0].oski_is_pack), None)
        for contact in self:
            contact.oski_welcome_prices = table
            contact.oski_welcome_pack_price = format_price_fr(pack[2]) if pack else False
            contact.oski_welcome_pack_regular = format_price_fr(pack[1]) if pack else False

    @api.depends_context(SAMPLE_CTX)
    def _compute_oski_welcome(self):
        # sudo : l'offre n'est lisible que par les administrateurs ; ce rendu
        # sert aux courriels et à l'aperçu côté Marketing.
        sample = self.env.context.get(SAMPLE_CTX)
        Enrollment = self.env['oski.automation.enrollment'].sudo()
        percent = self.env['oski.welcome.offer'].sudo()._welcome_percent()
        by_contact = {}
        for enr in Enrollment.search([('contact_id', 'in', self.ids), ('offer_id', '!=', False)],
                                     order='id'):
            by_contact[enr.contact_id.id] = enr
        base_url = self[:1].get_base_url() if self else ''
        for contact in self:
            enr = by_contact.get(contact.id)
            code = enr.offer_id.coupon_id.code if enr else False
            deadline = enr.offer_id.deadline if enr else False
            if sample:
                # Aperçu et envoi de test : un contact sans offre affiche un exemple.
                code = code or SAMPLE_CODE
                if not deadline:
                    seq = self.env['oski.automation.sequence'].sudo().search([], limit=1)
                    now = fields.Datetime.now()
                    deadline = seq._slot(now, 3) if seq else now + timedelta(hours=72)
            contact.oski_welcome_code = code or False
            contact.oski_welcome_deadline_fmt = format_deadline_fr(deadline) if code else False
            contact.oski_welcome_url = (
                '%s/coupon/%s?r=/shop' % (base_url, quote(code)) if code else False)
            contact.oski_welcome_percent = percent
