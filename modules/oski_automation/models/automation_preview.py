from markupsafe import Markup

from odoo import fields, models

from .mailing_mailing import SAMPLE_CTX


class OskiAutomationPreview(models.TransientModel):
    _name = 'oski.automation.preview'
    _description = "Aperçu d'un courriel d'automatisation"

    mailing_id = fields.Many2one('mailing.mailing', required=True, ondelete='cascade')
    contact_id = fields.Many2one('mailing.contact', string="Rendu pour", readonly=True)
    subject = fields.Char(string="Objet", readonly=True)
    preview_text = fields.Char(string="Texte d'aperçu", readonly=True)
    body = fields.Html(string="Courriel", sanitize=False, readonly=True)

    def _render(self):
        for rec in self:
            mailing = rec.mailing_id.with_context(**{SAMPLE_CTX: True})
            contact = mailing._oski_sample_contact().with_context(**{SAMPLE_CTX: True})
            if not contact:
                rec.write({'subject': mailing.subject, 'body': mailing.body_html})
                continue
            cid = contact.id
            rec.write({
                'contact_id': cid,
                'subject': mailing._render_field('subject', [cid], compute_lang=False)[cid],
                'preview_text': mailing._render_field('preview', [cid], compute_lang=False)[cid]
                if mailing.preview else False,
                'body': Markup(mailing._render_field('body_html', [cid], compute_lang=False)[cid]),
            })
