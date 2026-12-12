from datetime import timedelta

from odoo import api, fields, models

from .mail_layout import layout

PLACEHOLDER_BODY = layout(
    '<p>Bonjour,</p><p>[Texte du courriel à rédiger]</p>'
    '<p>L\'équipe OdooSkills</p>')


class OskiAutomationStep(models.Model):
    _name = 'oski.automation.step'
    _description = "Étape (courriel) d'une séquence automatique"
    _order = 'sequence_id, day, variant, id'

    sequence_id = fields.Many2one('oski.automation.sequence', string="Séquence",
                                  required=True, ondelete='cascade', index=True)
    name = fields.Char(string="Rôle", required=True,
                       help="Repère interne, ex. « Bienvenue + 3 articles ».")
    day = fields.Integer(string="Jour", required=True, default=1,
                         help="Jour d'envoi, compté depuis l'entrée dans la séquence.")
    variant = fields.Selection([
        ('all', "Commune"),
        ('fonc', "Fonctionnelle"),
        ('tech', "Technique"),
    ], string="Variante", required=True, default='all',
        help="Fonctionnelle / Technique : seulement pour ce profil. Commune : pour tous "
             "(et pour un profil sans variante ce jour-là).")
    activates_offer = fields.Boolean(
        string="Active l'offre",
        help="À l'envoi, active l'offre de bienvenue (−30 %, 72 h). Suspendu pendant une campagne.")
    offer_reminder = fields.Boolean(
        string="Rappel d'offre",
        help="N'est envoyé que si l'offre est encore active (pas utilisée, pas expirée).")
    active = fields.Boolean(string="Envoyée", default=True,
                            help="Décochée : l'étape est sautée, les autres continuent.")
    mailing_id = fields.Many2one('mailing.mailing', string="Courriel modèle",
                                 readonly=True, ondelete='restrict', copy=False,
                                 context={'active_test': False})
    subject = fields.Char(related='mailing_id.subject', readonly=False, string="Objet")
    preview = fields.Char(related='mailing_id.preview', readonly=False, string="Texte d'aperçu")

    sent_count = fields.Integer(compute='_compute_stats', string="Envoyés")
    clicked_count = fields.Integer(compute='_compute_stats', string="Cliqués")
    click_rate = fields.Float(compute='_compute_stats', string="Clics (%)")
    unsubscribed_count = fields.Integer(compute='_compute_stats', string="Désinscriptions")
    order_count = fields.Integer(compute='_compute_stats', string="Ventes",
                                 help="Inscrits qui ont acheté après ce courriel, avant le suivant.")

    # ------------------------------------------------------------------
    # Courriel modèle
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        steps = super().create(vals_list)
        for step in steps:
            if step.mailing_id:
                step.mailing_id.sudo().oski_automation_step_id = step
            else:
                step.mailing_id = step._create_template_mailing()
        return steps

    def _create_template_mailing(self, subject=None, body=None):
        """Mailing archivé, sans destinataire : il n'est jamais envoyé lui-même,
        le moteur le copie pour chaque envoi. Même désarchivé et envoyé par
        erreur, il n'atteint personne (domaine vide)."""
        self.ensure_one()
        globale = self.sequence_id._globale()
        body = body or PLACEHOLDER_BODY
        mailing = self.env['mailing.mailing'].sudo().create({
            'subject': subject or self.name,
            'mailing_type': 'mail',
            'mailing_model_id': self.env['ir.model']._get_id('mailing.list'),
            'contact_list_ids': [(6, 0, globale.ids)],
            'mailing_domain': "[('id', '=', 0)]",
            'campaign_id': self.sequence_id.campaign_id.id or False,
            'body_arch': body,
            'body_html': body,
            'oski_automation_template': True,
        })
        mailing.write({'active': False, 'oski_automation_step_id': self.id})
        return mailing

    def _send_to(self, enrollments):
        """Copie le courriel modèle et l'envoie aux inscrits donnés."""
        self.ensure_one()
        contacts = enrollments.contact_id
        seq = self.sequence_id
        vals = {
            'active': True,
            'state': 'draft',
            'schedule_type': 'now',
            'contact_list_ids': [(6, 0, seq._globale().ids)],
            'oski_automation_template': False,
            'oski_automation_step_id': self.id,
        }
        if seq.campaign_id:
            vals['campaign_id'] = seq.campaign_id.id
        template = self.mailing_id.sudo()
        if not template.user_id or template.user_id == self.env.ref('base.user_root'):
            vals['user_id'] = self.env.ref('base.user_admin').id
        vals['email_from'] = seq._sender_for(template)
        # Sans notification « Vous avez été assigné à… » à chaque envoi.
        mailing = template.with_context(mail_auto_subscribe_no_notify=True).copy(vals).with_env(self.env)
        # Après la création : le domaine est recalculé quand les listes changent.
        mailing.mailing_domain = repr([('id', 'in', contacts.ids)])
        mailing.action_send_mail(res_ids=contacts.ids)
        return mailing

    # ------------------------------------------------------------------
    # Statistiques
    # ------------------------------------------------------------------
    def _sent_mailings(self):
        return self.env['mailing.mailing'].sudo().with_context(active_test=False).search([
            ('oski_automation_step_id', 'in', self.ids),
            ('oski_automation_template', '=', False)])

    def _compute_stats(self):
        Trace = self.env['mailing.trace'].sudo()
        Sub = self.env['mailing.subscription'].sudo()
        mailings = self._sent_mailings()
        traces = Trace.search([('mass_mailing_id', 'in', mailings.ids),
                               ('trace_status', 'not in', ('error', 'cancel', 'bounce'))])
        by_step = {}
        for trace in traces:
            by_step.setdefault(trace.mass_mailing_id.oski_automation_step_id.id, Trace)
            by_step[trace.mass_mailing_id.oski_automation_step_id.id] |= trace
        Enrollment = self.env['oski.automation.enrollment'].sudo()
        for step in self:
            step_traces = by_step.get(step.id, Trace)
            step.sent_count = len(step_traces)
            step.clicked_count = len(step_traces.filtered('links_click_datetime'))
            step.click_rate = 100.0 * step.clicked_count / step.sent_count if step.sent_count else 0.0
            unsub = 0
            for trace in step_traces:
                if not trace.sent_datetime:
                    continue
                unsub += bool(Sub.search_count([
                    ('contact_id', '=', trace.res_id),
                    ('opt_out', '=', True),
                    ('opt_out_datetime', '>=', trace.sent_datetime),
                    ('opt_out_datetime', '<', trace.sent_datetime + timedelta(days=3)),
                ]))
            step.unsubscribed_count = unsub
            # Vente après ce courriel = inscrit converti dont c'était le dernier courriel reçu.
            converted = Enrollment.search([
                ('sequence_id', '=', step.sequence_id.id), ('state', '=', 'converted'),
                ('mailing_ids', '!=', False)])
            step.order_count = len(converted.filtered(
                lambda e: e.mailing_ids.sorted('id')[-1:].oski_automation_step_id == step))

    # ------------------------------------------------------------------
    # Actions de l'écran
    # ------------------------------------------------------------------
    def _ensure_mailing(self):
        for step in self.filtered(lambda s: not s.mailing_id):
            step.mailing_id = step._create_template_mailing()

    def action_edit_mail(self):
        self.ensure_one()
        self._ensure_mailing()
        return {
            'type': 'ir.actions.act_window',
            'name': "Courriel — %s" % self.name,
            'res_model': 'mailing.mailing',
            'res_id': self.mailing_id.id,
            'view_mode': 'form',
            'views': [(self.env.ref('oski_automation.mailing_template_view_form').id, 'form')],
            'context': {'active_test': False},
            'target': 'current',
        }

    def action_preview(self):
        self.ensure_one()
        self._ensure_mailing()
        return self.mailing_id.action_oski_preview()

    def action_send_test(self):
        self.ensure_one()
        self._ensure_mailing()
        self._sync_sender()
        return self.mailing_id.action_oski_send_test()

    def _sync_sender(self):
        """Le test part avec l'expéditeur réel de la séquence."""
        for step in self.filtered('mailing_id'):
            sender = step.sequence_id._sender_for(step.mailing_id)
            if step.mailing_id.email_from != sender:
                step.mailing_id.sudo().email_from = sender

    def action_open_mailings(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('mass_mailing.mailing_mailing_action_mail')
        action.update({
            'domain': [('id', 'in', self._sent_mailings().ids)],
            'context': {'create': False},
            'view_mode': 'list,form',
            'views': [(False, 'list'), (False, 'form')],
        })
        return action
