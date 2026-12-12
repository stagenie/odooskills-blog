from datetime import timedelta

from odoo import api, fields, models


class OskiAutomationEnrollment(models.Model):
    _name = 'oski.automation.enrollment'
    _description = "Inscrit d'une séquence automatique"
    _order = 'enrolled_at desc, id desc'
    _rec_name = 'email'

    sequence_id = fields.Many2one('oski.automation.sequence', string="Séquence",
                                  required=True, index=True, ondelete='cascade')
    contact_id = fields.Many2one(
        'mailing.contact', string="Contact", required=True, index=True, ondelete='cascade')
    email = fields.Char(string="E-mail", required=True, index=True, help="Adresse normalisée.")
    offer_id = fields.Many2one('oski.welcome.offer', string="Offre de bienvenue", ondelete='set null')
    coupon_code = fields.Char(related='offer_id.coupon_id.code', string="Code")
    offer_state = fields.Selection(related='offer_id.state', string="État de l'offre")
    offer_deadline = fields.Datetime(related='offer_id.deadline', string="Échéance de l'offre")
    profile = fields.Selection(
        [('fonctionnel', "Fonctionnel"), ('technique', "Technique")],
        string="Profil", required=True, default='fonctionnel')
    step = fields.Integer(string="Courriels reçus", default=0)
    last_day = fields.Integer(string="Dernier jour traité", default=0)
    enrolled_at = fields.Datetime(string="Entrée", required=True, default=fields.Datetime.now)
    next_send_at = fields.Datetime(string="Prochain envoi", index=True)
    last_sent_at = fields.Datetime(string="Dernier envoi")
    postpone_count = fields.Integer(string="Reports", default=0)
    state = fields.Selection([
        ('running', "En cours"),
        ('campaign', "Suspendue (campagne)"),
        ('converted', "Achat"),
        ('stopped', "Arrêtée"),
        ('done', "Terminée"),
    ], string="État", default='running', required=True, index=True)
    stop_reason = fields.Char(string="Motif d'arrêt")
    order_id = fields.Many2one('sale.order', string="Commande", ondelete='set null')
    mailing_ids = fields.Many2many('mailing.mailing', string="Courriels envoyés",
                                   context={'active_test': False})

    _unique_email = models.Constraint(
        'UNIQUE (sequence_id, email)', "Une seule inscription par adresse et par séquence.")

    def _is_reachable(self):
        """Contact toujours abonné à la Globale et hors liste noire."""
        self.ensure_one()
        contact = self.contact_id.sudo()
        globale = self.sequence_id._globale()
        if not contact.exists() or contact.is_blacklisted or not globale:
            return False
        return bool(contact.subscription_ids.filtered(
            lambda s: s.list_id == globale and not s.opt_out))

    def _recently_mailed(self, now):
        """Mailing de masse hors automatisation reçu depuis peu."""
        self.ensure_one()
        hours = self.sequence_id.same_day_hours
        return bool(self.env['mailing.trace'].sudo().search_count([
            ('email', '=', self.email),
            ('sent_datetime', '>=', now - timedelta(hours=hours)),
            ('mass_mailing_id.oski_automation_step_id', '=', False),
        ]))

    def _mark_converted(self, order=False):
        vals = {'state': 'converted', 'next_send_at': False}
        if order:
            vals['order_id'] = order.id
        self.write(vals)

    def action_stop(self):
        self.filtered(lambda e: e.state in ('running', 'campaign')).write({
            'state': 'stopped', 'stop_reason': "Arrêt manuel", 'next_send_at': False})

    @api.model
    def _on_orders_confirmed(self, orders):
        """Arrête les séquences des acheteurs d'un ebook."""
        by_email = {}
        for order in orders:
            if not order.order_line.product_id.product_tmpl_id.ebook_ids:
                continue
            email = order.partner_id.email_normalized
            if email:
                by_email.setdefault(email, order)
        if not by_email:
            return
        running = self.sudo().search([
            ('email', 'in', list(by_email)), ('state', 'in', ('running', 'campaign'))])
        for enr in running:
            enr._mark_converted(by_email[enr.email])
