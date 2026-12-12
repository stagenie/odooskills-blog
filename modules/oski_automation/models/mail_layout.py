"""Mise en page des courriels d'automatisation.

L'éditeur de mailing d'Odoo 19 ne rend modifiable que ce qui se trouve dans
``.o_mail_wrapper_td`` (cf. mass_mailing/static/src/themes/theme_wrapper.xml) :
un corps sans cet habillage s'affiche mais reste verrouillé. Les styles sont en
ligne pour les messageries, l'éditeur les recalcule à chaque enregistrement.
"""
from markupsafe import Markup

_LAYOUT = Markup(
    '<div data-name="Mailing" class="o_layout oe_unremovable oe_unmovable o_default_theme" '
    'style="background-color: #f7f5f2; padding: 24px 12px;">'
    '<div class="container o_mail_wrapper o_mail_regular oe_unremovable" '
    'style="max-width: 600px; margin: 0 auto; padding: 0;">'
    '<div class="row mw-100 mx-0" style="margin: 0;">'
    '<div class="col o_mail_no_options o_mail_wrapper_td bg-white oe_structure" '
    'style="background-color: #ffffff; padding: 0; font-family: Arial, Helvetica, sans-serif;">'
    '<section class="s_text_block o_mail_snippet_general" data-snippet="s_text_block" '
    'data-name="Text" data-vxml="001" style="padding: 20px 28px; background-color: #21112e;">'
    '<div class="container s_allow_columns" style="padding: 0;">'
    '<p style="margin: 0; font-size: 19px; font-weight: bold; color: #f4eedd;">OdooSkills</p>'
    '</div></section>'
    '<section class="s_text_block o_mail_snippet_general" data-snippet="s_text_block" '
    'data-name="Text" data-vxml="001" '
    'style="padding: 28px; font-size: 15px; line-height: 1.6; color: #4a4453;">'
    '<div class="container s_allow_columns" style="padding: 0;">%s</div>'
    '</section>'
    '<section class="s_text_block o_mail_snippet_general" data-snippet="s_text_block" '
    'data-name="Text" data-vxml="001" style="padding: 16px 28px; background-color: #f7f5f2;">'
    '<div class="container s_allow_columns" style="padding: 0;">'
    '<p style="margin: 0; text-align: center; font-size: 12px; color: #6b6577;">'
    'Vous recevez ce courriel parce que vous êtes inscrit à la newsletter OdooSkills.<br/>'
    '<a href="/unsubscribe_from_list" style="font-size: 12px; color: #714b67;">Se désinscrire</a><br/>'
    'Odoo &amp; AI Skills LLC · odooskills.com</p>'
    '</div></section>'
    '</div></div></div></div>')


def layout(content):
    """Corps complet, modifiable dans l'éditeur, avec lien de désinscription."""
    return _LAYOUT % Markup(content)
