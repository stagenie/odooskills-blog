from urllib.parse import urlparse

from odoo import models


class LinkTracker(models.Model):
    _inherit = 'link.tracker'

    def _get_title_from_url(self, url):
        """Les liens « appliquer mon code » sont uniques par destinataire : sans
        ceci, chaque envoi ferait une requête vers le site pour en lire le
        titre, et cette requête appliquerait le code à une session robot."""
        if urlparse(url).path.startswith('/coupon/'):
            return "Appliquer le code de bienvenue"
        return super()._get_title_from_url(url)
