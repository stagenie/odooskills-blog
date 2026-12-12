from odoo import models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _action_confirm(self):
        res = super()._action_confirm()
        # sudo : la confirmation se fait aussi en public (paiement web).
        self.env['oski.automation.enrollment'].sudo()._on_orders_confirmed(self)
        return res
