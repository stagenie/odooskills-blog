from odoo import fields, models
from odoo.exceptions import UserError

SAMPLE_CTX = 'oski_automation_sample'


class MailingMailing(models.Model):
    _inherit = 'mailing.mailing'

    oski_automation_step_id = fields.Many2one(
        'oski.automation.step', string="Étape d'automatisation", index='btree_not_null',
        ondelete='set null', copy=True)
    oski_automation_template = fields.Boolean(
        string="Modèle d'automatisation", copy=False,
        help="Courriel modèle d'une étape : jamais envoyé lui-même, copié à chaque envoi.")

    def _oski_refuse_template(self):
        if any(m.oski_automation_template for m in self):
            raise UserError(
                "Ce courriel est le modèle d'une étape d'automatisation : il ne "
                "s'envoie pas à une liste. Utilisez « M'envoyer un test » depuis l'étape.")

    def action_launch(self):
        self._oski_refuse_template()
        return super().action_launch()

    def action_put_in_queue(self):
        self._oski_refuse_template()
        return super().action_put_in_queue()

    def action_send_mail(self, res_ids=None):
        self._oski_refuse_template()
        return super().action_send_mail(res_ids=res_ids)

    def _oski_sample_contact(self):
        """Contact servant à l'aperçu : un inscrit qui a un code, sinon le
        premier contact venu (le code d'exemple est alors affiché)."""
        enr = self.env['oski.automation.enrollment'].sudo().search(
            [('offer_id', '!=', False)], order='id desc', limit=1)
        return enr.contact_id or self.env['mailing.contact'].sudo().search([], limit=1)

    def action_oski_preview(self):
        self.ensure_one()
        preview = self.env['oski.automation.preview'].create({'mailing_id': self.id})
        preview._render()
        return {
            'type': 'ir.actions.act_window',
            'name': "Aperçu",
            'res_model': 'oski.automation.preview',
            'res_id': preview.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_oski_send_test(self):
        self.ensure_one()
        self.oski_automation_step_id._sync_sender()
        return {
            'type': 'ir.actions.act_window',
            'name': "M'envoyer un test",
            'res_model': 'mailing.mailing.test',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_mass_mailing_id': self.id, SAMPLE_CTX: True},
        }
