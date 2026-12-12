from datetime import timedelta, timezone
from urllib.parse import quote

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


class MailingContact(models.Model):
    _inherit = 'mailing.contact'

    # Champs dynamiques des courriels d'automatisation, insérables depuis
    # l'éditeur de mailing : {{ object.oski_welcome_code }}, etc.
    oski_welcome_code = fields.Char(compute='_compute_oski_welcome', string="Code de bienvenue")
    oski_welcome_deadline_fmt = fields.Char(compute='_compute_oski_welcome', string="Échéance de l'offre (texte)")
    oski_welcome_url = fields.Char(compute='_compute_oski_welcome', string="Lien qui applique le code")
    oski_welcome_percent = fields.Integer(compute='_compute_oski_welcome', string="Remise de bienvenue (%)")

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
        base_url = self.get_base_url() if self else ''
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
