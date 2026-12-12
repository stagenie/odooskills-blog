{
    'name': 'OdooSkills - Automatisation',
    'version': '19.0.1.0.0',
    'category': 'Marketing/Email Marketing',
    'summary': "Séquences de courriels automatiques : bienvenue avec offre −30 %, étapes éditables, statistiques",
    'description': """
Automatisation OdooSkills
=========================

Petite application de séquences de courriels.

* **Séquences** : un déclencheur (aujourd'hui : nouvel inscrit de la
  Newsletter Globale), un interrupteur, l'heure d'envoi, les gardes ;
* **Étapes** : un courriel par étape (J+n, variante fonctionnelle /
  technique / commune), édité dans l'éditeur de mailing d'Odoo, avec aperçu,
  envoi de test et statistiques (envoyés, clics, désinscriptions, ventes) ;
* **Inscrits** : où en est chacun, son code, sa commande.

Séquence livrée : « Bienvenue » (5 courriels, offre personnelle −30 % de 72 h
au 4ᵉ, rappel au 5ᵉ), désactivée à l'installation.

Règles : arrêt à l'achat, à la désinscription, en liste noire ; offre
suspendue pendant une campagne ``oski.promo.campaign`` ; jamais le même jour
qu'un mailing de masse.

Spec : docs/superpowers/specs/2026-12-11-sequence-bienvenue-design.md
""",
    'author': 'ADICOPS',
    'website': 'https://odooskills.com',
    'license': 'LGPL-3',
    'depends': ['mass_mailing', 'oski_lead_magnet', 'oski_ebook_lifecycle', 'oski_promo'],
    'data': [
        'security/ir.model.access.csv',
        'data/utm_campaign.xml',
        'data/welcome_sequence.xml',
        'data/ir_cron.xml',
        'views/mailing_template_views.xml',
        'views/automation_preview_views.xml',
        'views/automation_step_views.xml',
        'views/automation_enrollment_views.xml',
        'views/automation_sequence_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': True,
}
