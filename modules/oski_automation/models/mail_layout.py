"""Mise en page des courriels d'automatisation.

L'éditeur de mailing d'Odoo 19 ne rend modifiable que ce qui se trouve dans
``.o_mail_wrapper_td`` (cf. mass_mailing/static/src/themes/theme_wrapper.xml) :
un corps sans cet habillage s'affiche mais reste verrouillé. Les styles sont en
ligne pour les messageries, l'éditeur les recalcule à chaque enregistrement.
"""
from markupsafe import Markup

_LAYOUT = Markup(
    '<div data-name="Mailing" class="o_layout oe_unremovable oe_unmovable o_default_theme">'
    '<div class="container o_mail_wrapper o_mail_regular oe_unremovable">'
    '<div class="row mw-100 mx-0">'
    '<div class="col o_mail_no_options o_mail_wrapper_td bg-white oe_structure">'
    '<section class="s_text_block o_mail_snippet_general pt24 pb24" data-snippet="s_text_block" '
    'data-name="Text" data-vxml="001" style="padding: 24px 15px;">'
    '<div class="container s_allow_columns">%s</div>'
    '</section>'
    '<section class="s_text_block o_mail_snippet_general pt16 pb16" data-snippet="s_text_block" '
    'data-name="Text" data-vxml="001" style="padding: 16px 15px;">'
    '<div class="container s_allow_columns">'
    '<p style="text-align: center; font-size: 12px; color: #6c757d;">'
    'Vous recevez ce courriel parce que vous êtes inscrit à la newsletter OdooSkills.<br/>'
    '<a href="/unsubscribe_from_list" style="color: #6c757d;">Se désinscrire</a></p>'
    '</div></section>'
    '</div></div></div></div>')


def layout(content):
    """Corps complet, modifiable dans l'éditeur, avec lien de désinscription."""
    return _LAYOUT % Markup(content)
