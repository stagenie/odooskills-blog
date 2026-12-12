import logging
import secrets
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from psycopg2 import IntegrityError

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import mute_logger

_logger = logging.getLogger(__name__)

PARIS = ZoneInfo('Europe/Paris')


class OskiAutomationSequence(models.Model):
    _name = 'oski.automation.sequence'
    _description = "Séquence de courriels automatique"
    _order = 'sequence, id'

    name = fields.Char(string="Nom", required=True)
    sequence = fields.Integer(default=10)
    trigger = fields.Selection(
        [('welcome', "Nouvel inscrit de la Newsletter Globale")],
        string="Déclencheur", required=True, default='welcome',
        help="Qui entre dans la séquence. Bienvenue : tout nouveau contact de la "
             "Newsletter Globale, hors clients, liste noire, désinscrits et "
             "personnes ayant déjà eu une offre de bienvenue.")
    enabled = fields.Boolean(
        string="Active", default=False, copy=False,
        help="Interrupteur : rien n'entre ni ne part tant qu'elle est inactive.")
    start_date = fields.Datetime(
        string="En service depuis", copy=False, readonly=True,
        help="Posée à la première activation : seuls les contacts créés après "
             "entrent (pas de rattrapage).")
    send_hour = fields.Integer(string="Heure d'envoi (Paris)", default=10)
    min_age_minutes = fields.Integer(
        string="Délai avant entrée (min)", default=30,
        help="Laisse le temps au consentement après téléchargement et à un achat immédiat.")
    campaign_guard_days = fields.Integer(
        string="Garde campagne (jours)", default=10,
        help="L'offre ne part pas si une campagne promo est en cours ou commence dans ce délai.")
    campaign_resume_days = fields.Integer(
        string="Reprise après campagne (jours)", default=14)
    same_day_hours = fields.Integer(
        string="Écart minimal avec un mailing (h)", default=20,
        help="Un courriel de séquence est reporté d'un jour si le contact a reçu "
             "un mailing de masse depuis moins d'heures que ceci.")
    max_postpone = fields.Integer(string="Reports maximum", default=3)
    test_minutes_per_day = fields.Integer(
        string="Mode recette : minutes par jour", default=0,
        help="0 en production. Sinon, un « jour » de séquence dure ce nombre de "
             "minutes : toute la série se déroule en moins d'une heure.")
    email_from = fields.Char(
        string="Expéditeur",
        help="Ex. « OdooSkills <contact@odooskills.com> ». Vide : l'adresse de la société. "
             "Doit être une adresse du domaine accepté par le serveur d'envoi (Mailjet).")
    campaign_id = fields.Many2one('utm.campaign', string="Campagne UTM",
                                  help="Rattache les courriels envoyés, pour les statistiques.")
    reference_rate = fields.Float(
        string="Référence (%)", default=4.0,
        help="Taux d'achat à 30 jours des inscrits avant la séquence (mesuré en prod le 11/12/2026).")
    step_ids = fields.One2many('oski.automation.step', 'sequence_id', string="Étapes",
                               context={'active_test': False})
    enrollment_ids = fields.One2many('oski.automation.enrollment', 'sequence_id', string="Inscrits")

    enrolled_count = fields.Integer(compute='_compute_stats', string="Inscrits")
    running_count = fields.Integer(compute='_compute_stats', string="En cours")
    converted_count = fields.Integer(compute='_compute_stats', string="Achats")
    conversion_rate = fields.Float(compute='_compute_stats', string="Taux d'achat (%)")
    revenue = fields.Monetary(compute='_compute_stats', string="Chiffre d'affaires",
                              currency_field='currency_id')
    currency_id = fields.Many2one('res.currency', compute='_compute_stats')

    @api.depends('enrollment_ids.state', 'enrollment_ids.order_id')
    def _compute_stats(self):
        for seq in self:
            enrs = seq.enrollment_ids
            converted = enrs.filtered(lambda e: e.state == 'converted')
            seq.enrolled_count = len(enrs)
            seq.running_count = len(enrs.filtered(lambda e: e.state in ('running', 'campaign')))
            seq.converted_count = len(converted)
            seq.conversion_rate = 100.0 * len(converted) / len(enrs) if enrs else 0.0
            orders = converted.order_id.sudo()
            seq.currency_id = orders[:1].currency_id or self.env.company.currency_id
            seq.revenue = sum(orders.mapped('amount_total'))

    def write(self, vals):
        if vals.get('enabled'):
            for seq in self.filtered(lambda s: not s.start_date):
                seq.start_date = fields.Datetime.now()
        return super().write(vals)

    def action_toggle_enabled(self):
        for seq in self:
            if not seq.enabled and not seq.step_ids.filtered('active'):
                raise UserError("La séquence n'a aucune étape active.")
            seq.enabled = not seq.enabled

    def _action_open(self, xmlid, domain):
        action = self.env['ir.actions.act_window']._for_xml_id(xmlid)
        action['domain'] = domain
        action['context'] = {'default_sequence_id': self.id}
        return action

    def action_open_enrollments(self):
        self.ensure_one()
        return self._action_open('oski_automation.automation_enrollment_action',
                                 [('sequence_id', '=', self.id)])

    def action_open_converted(self):
        self.ensure_one()
        return self._action_open('oski_automation.automation_enrollment_action',
                                 [('sequence_id', '=', self.id), ('state', '=', 'converted')])

    # ------------------------------------------------------------------
    # Calendrier
    # ------------------------------------------------------------------
    def _slot(self, base_dt, days):
        """Créneau `days` jours après `base_dt` (UTC naïf), à l'heure d'envoi de
        Paris. Retourne de l'UTC naïf, comme les champs Datetime."""
        self.ensure_one()
        if self.test_minutes_per_day > 0:
            return base_dt + timedelta(minutes=self.test_minutes_per_day * days)
        local = base_dt.replace(tzinfo=timezone.utc).astimezone(PARIS)
        target = datetime.combine(local.date() + timedelta(days=days),
                                  time(self.send_hour % 24), tzinfo=PARIS)
        return target.astimezone(timezone.utc).replace(tzinfo=None)

    def _email_from(self):
        """Expéditeur des courriels : celui de la séquence, sinon la société.
        Jamais l'utilisateur courant (le cron tourne sous OdooBot)."""
        self.ensure_one()
        return self.email_from or self.env.company.email_formatted or None

    def _sender_for(self, mailing):
        """Expéditeur à poser sur un courriel : jamais vide (contrainte SQL)."""
        return self._email_from() or mailing.email_from

    def _postpone_delta(self):
        self.ensure_one()
        if self.test_minutes_per_day > 0:
            return timedelta(minutes=self.test_minutes_per_day)
        return timedelta(days=1)

    def _days(self):
        """Jours d'envoi des étapes actives, dans l'ordre."""
        self.ensure_one()
        return sorted(set(self.step_ids.filtered('active').mapped('day')))

    def _next_day(self, after):
        return next((d for d in self._days() if d > after), None)

    def _step_for(self, day, profile):
        """Étape du jour pour ce profil : sa variante, sinon la commune."""
        self.ensure_one()
        steps = self.step_ids.filtered(lambda s: s.active and s.day == day)
        wanted = 'tech' if profile == 'technique' else 'fonc'
        return (steps.filtered(lambda s: s.variant == wanted)
                or steps.filtered(lambda s: s.variant == 'all'))[:1]

    # ------------------------------------------------------------------
    # Qui est client, qui est joignable
    # ------------------------------------------------------------------
    @api.model
    def _globale(self):
        return self.env.ref('mass_mailing.mailing_list_data', raise_if_not_found=False)

    @api.model
    def _client_category_ids(self):
        """Étiquettes « client » : celles posées à l'achat par
        oski_ebook_lifecycle, plus toute étiquette nommée « Client… »."""
        cats = self.env['oski.ebook'].sudo().with_context(active_test=False).search([]).partner_category_id
        cats |= self.env['product.template'].sudo().with_context(active_test=False).search(
            [('lifecycle_tier_category_id', '!=', False)]).lifecycle_tier_category_id
        cats |= self.env['res.partner.category'].sudo().search([('name', '=ilike', 'client%')])
        return cats.ids

    @api.model
    def _client_emails(self, emails):
        """Adresses (normalisées) ayant acheté un ebook ou portant une étiquette client."""
        emails = [e for e in emails if e]
        if not emails:
            return set()
        found = set()
        cat_ids = self._client_category_ids()
        if cat_ids:
            contacts = self.env['mailing.contact'].sudo().search([
                ('email_normalized', 'in', emails), ('tag_ids', 'in', cat_ids)])
            found |= set(contacts.mapped('email_normalized'))
            partners = self.env['res.partner'].sudo().search([
                ('email_normalized', 'in', emails), ('category_id', 'in', cat_ids)])
            found |= set(partners.mapped('email_normalized'))
        orders = self.env['sale.order'].sudo().search([
            ('state', '=', 'sale'),
            ('partner_id.email_normalized', 'in', emails),
            ('order_line.product_id.product_tmpl_id.ebook_ids', '!=', False),
        ])
        found |= set(orders.partner_id.mapped('email_normalized'))
        return found

    @api.model
    def _profile_of(self, contact):
        lists = contact.subscription_ids.filtered(lambda s: not s.opt_out).list_id
        if any('tech' in (lst.name or '').lower() for lst in lists):
            return 'technique'
        return 'fonctionnel'

    # ------------------------------------------------------------------
    # Campagnes
    # ------------------------------------------------------------------
    def _campaign_blocking(self, now):
        self.ensure_one()
        return bool(self.env['oski.promo.campaign'].sudo().search_count([
            ('applied', '=', True),
            ('date_end', '>', now),
            ('date_start', '<=', now + timedelta(days=self.campaign_guard_days)),
        ]))

    def _resume_after_campaigns(self, now):
        self.ensure_one()
        waiting = self.enrollment_ids.filtered(lambda e: e.state == 'campaign')
        if not waiting or self._campaign_blocking(now):
            return
        ended = self.env['oski.promo.campaign'].sudo().search([
            ('applied', '=', True), ('date_end', '<=', now)], order='date_end desc', limit=1)
        if ended and now < ended.date_end + timedelta(days=self.campaign_resume_days):
            return
        waiting.write({'state': 'running', 'next_send_at': self._slot(now, 1), 'postpone_count': 0})

    # ------------------------------------------------------------------
    # Entrée
    # ------------------------------------------------------------------
    def _enroll_new_contacts(self, now):
        self.ensure_one()
        return getattr(self, '_enroll_%s' % self.trigger)(now)

    def _enroll_welcome(self, now):
        Enrollment = self.env['oski.automation.enrollment']
        globale = self._globale()
        first_day = self._next_day(0)
        if not (self.start_date and globale and first_day):
            return Enrollment
        contacts = self.env['mailing.contact'].sudo().search([
            ('create_date', '>=', self.start_date),
            ('create_date', '<=', now - timedelta(minutes=self.min_age_minutes)),
            ('email_normalized', '!=', False),
            ('is_blacklisted', '=', False),
            ('subscription_ids', 'any', [('list_id', '=', globale.id), ('opt_out', '=', False)]),
        ], order='create_date, id')
        if not contacts:
            return Enrollment
        emails = list(set(contacts.mapped('email_normalized')))
        taken = set(Enrollment.search([
            ('sequence_id', '=', self.id), ('email', 'in', emails)]).mapped('email'))
        Offer = self.env['oski.welcome.offer'].sudo()
        taken |= {(e or '').strip().lower() for e in Offer.search([('email', 'in', emails)]).mapped('email')}
        taken |= self._client_emails([e for e in emails if e not in taken])

        created = Enrollment
        seen = set()
        for contact in contacts:
            email = contact.email_normalized
            if email in taken or email in seen:
                continue
            seen.add(email)
            created |= self._create_welcome_enrollment(contact, email, now, first_day)
        if created:
            _logger.info("Automatisation « %s » : %s nouvel(s) inscrit(s)", self.name, len(created))
        return created

    def _create_welcome_enrollment(self, contact, email, now, first_day):
        Offer = self.env['oski.welcome.offer'].sudo()
        partner = self.env['res.partner'].sudo().search(
            [('email_normalized', '=', email)], limit=1)
        try:
            with mute_logger('odoo.sql_db'), self.env.cr.savepoint():
                # Offre dormante et SANS courriel (contrairement à
                # Offer.create_for_email) : l'étape « active l'offre » l'activera.
                offer = Offer.create({
                    'email': email,
                    'partner_id': partner.id or False,
                    'coupon_id': Offer._create_coupon(partner).id,
                    'token': secrets.token_urlsafe(24),
                    'source': 'sequence',
                    'state': 'dormant',
                })
                return self.env['oski.automation.enrollment'].create({
                    'sequence_id': self.id,
                    'contact_id': contact.id,
                    'email': email,
                    'offer_id': offer.id,
                    'profile': self._profile_of(contact),
                    'enrolled_at': now,
                    'next_send_at': self._slot(now, first_day),
                })
        except IntegrityError:
            _logger.info("Automatisation : %s déjà pris (offre ou séquence)", email)
            return self.env['oski.automation.enrollment']

    # ------------------------------------------------------------------
    # Envoi
    # ------------------------------------------------------------------
    def _advance(self, enr, day, now, sent=False):
        """Passe l'inscrit au-delà du jour `day` et planifie la suite."""
        nxt = self._next_day(day)
        vals = {'last_day': day, 'postpone_count': 0}
        if sent:
            vals.update(step=enr.step + 1, last_sent_at=now)
        if nxt is None:
            vals.update(state='done', next_send_at=False)
        else:
            vals['next_send_at'] = self._slot(now, nxt - day)
        enr.write(vals)

    def _process_due(self, now):
        self.ensure_one()
        due = self.enrollment_ids.filtered(
            lambda e: e.state == 'running' and e.next_send_at and e.next_send_at <= now)
        if not due:
            return {}
        clients = self._client_emails(due.mapped('email'))
        campaign_blocking = None
        batches = defaultdict(lambda: self.env['oski.automation.enrollment'])
        for enr in due:
            if enr.email in clients or enr.offer_state == 'used':
                enr._mark_converted()
                continue
            if not enr._is_reachable():
                enr.write({'state': 'stopped', 'stop_reason': "Désinscrit ou liste noire",
                           'next_send_at': False})
                continue
            day = self._next_day(enr.last_day)
            if day is None:
                enr.write({'state': 'done', 'next_send_at': False})
                continue
            step = self._step_for(day, enr.profile)
            if not step or (step.offer_reminder and enr.offer_state != 'active'):
                self._advance(enr, day, now)
                continue
            if step.activates_offer:
                if campaign_blocking is None:
                    campaign_blocking = self._campaign_blocking(now)
                if campaign_blocking:
                    enr.write({'state': 'campaign', 'next_send_at': False})
                    continue
            if enr.postpone_count < self.max_postpone and enr._recently_mailed(now):
                enr.write({'next_send_at': enr.next_send_at + self._postpone_delta(),
                           'postpone_count': enr.postpone_count + 1})
                continue
            batches[step] |= enr

        sent = {}
        for step, enrs in batches.items():
            if step.activates_offer:
                # Daté de l'envoi : l'échéance annoncée et le rappel restent alignés.
                hours = self.env['oski.welcome.offer'].sudo()._offer_hours()
                enrs.offer_id.sudo().filtered(lambda o: o.state == 'dormant').write({
                    'state': 'active',
                    'activated_at': now,
                    'deadline': now + timedelta(hours=hours),
                })
            for enr in enrs:
                self._advance(enr, step.day, now, sent=True)
            # Écritures avant l'envoi : l'envoi de masse valide la transaction
            # par lots, une reprise ne renverra donc pas le même courriel.
            mailing = step._send_to(enrs)
            enrs.write({'mailing_ids': [(4, mailing.id)]})
            sent[step] = mailing
        return sent

    # ------------------------------------------------------------------
    # Cron
    # ------------------------------------------------------------------
    def _run(self, now):
        self.ensure_one()
        self._enroll_new_contacts(now)
        self._resume_after_campaigns(now)
        return self._process_due(now)

    @api.model
    def _cron_run(self):
        now = fields.Datetime.now()
        for seq in self.search([('enabled', '=', True)]):
            seq._run(now)
        return True
