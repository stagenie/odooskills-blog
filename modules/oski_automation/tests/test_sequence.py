from datetime import datetime, timedelta, timezone

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.oski_automation.models.automation_sequence import PARIS
from odoo.addons.oski_automation.models.mailing_contact import SAMPLE_CODE, format_deadline_fr


@tagged('post_install', '-at_install')
class AutomationCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.seq = cls.env.ref('oski_automation.sequence_welcome')
        cls.seq.write({'enabled': True, 'test_minutes_per_day': 0})
        cls.seq.start_date = datetime(2020, 1, 1)
        cls.MC = cls.env['mailing.contact']
        cls.Enr = cls.env['oski.automation.enrollment']
        cls.globale = cls.env.ref('mass_mailing.mailing_list_data')
        cls.tech_list = cls.env['mailing.list'].create({'name': 'Newsletter Technique'})
        # Aucune campagne existante ne doit fausser la garde.
        cls.env['oski.promo.campaign'].search([]).write({'active': False})
        cls.now = fields.Datetime.now().replace(microsecond=0)

        cat = cls.env['res.partner.category'].create({'name': 'Client E2-20 test'})
        ebook = cls.env['oski.ebook'].create({
            'code': 'ZZ9', 'name': 'Ebook de test', 'partner_category_id': cat.id})
        cls.client_cat = cat
        cls.product = cls.env['product.product'].create({
            'name': 'Ebook de test', 'list_price': 29.0, 'type': 'service',
            'ebook_ids': [(6, 0, ebook.ids)]})

    def _contact(self, email, lists=None, age_minutes=60):
        lists = lists or self.globale
        contact = self.MC.create({'name': email, 'email': email,
                                  'list_ids': [(6, 0, lists.ids)]})
        self.env.cr.execute(
            "UPDATE mailing_contact SET create_date = %s WHERE id = %s",
            (self.now - timedelta(minutes=age_minutes), contact.id))
        contact.invalidate_recordset(['create_date'])
        return contact

    def _enroll(self, email, **kw):
        self._contact(email, **kw)
        self.seq._enroll_new_contacts(self.now)
        return self.Enr.search([('email', '=', email)])

    def _run_until(self, enr, step):
        """Fait passer les courriels jusqu'au n-ième inclus."""
        while enr.step < step and enr.state == 'running':
            self.seq._process_due(enr.next_send_at)

    def _confirm_order(self, email):
        partner = self.env['res.partner'].create({'name': email, 'email': email})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [(0, 0, {'product_id': self.product.id})]})
        order.action_confirm()
        return order

    def _step(self, sid):
        return self.env.ref('oski_automation.step_%s' % sid)


class TestEntry(AutomationCase):

    def test_entry_creates_dormant_offer_without_mail(self):
        mails_before = self.env['mail.mail'].search_count([])
        enr = self._enroll('new1@example.com')
        self.assertEqual(len(enr), 1)
        self.assertEqual(enr.state, 'running')
        self.assertEqual(enr.sequence_id, self.seq)
        self.assertEqual(enr.offer_id.state, 'dormant')
        self.assertTrue(enr.offer_id.coupon_id.code.startswith('OSK-'))
        self.assertEqual(enr.offer_id.source, 'sequence')
        self.assertEqual(self.env['mail.mail'].search_count([]), mails_before,
                         "L'entrée ne doit envoyer aucun courriel.")

    def test_no_entry_too_recent(self):
        self.assertFalse(self._enroll('fresh@example.com', age_minutes=5))

    def test_no_entry_before_start_date(self):
        self.seq.start_date = self.now
        self.assertFalse(self._enroll('old@example.com'))

    def test_activation_sets_start_date_once(self):
        seq = self.seq.copy({'name': 'Copie'})
        self.env['oski.automation.step'].create({
            'sequence_id': seq.id, 'name': 'Unique', 'day': 1})
        self.assertFalse(seq.start_date)
        seq.action_toggle_enabled()
        self.assertTrue(seq.enabled)
        first = seq.start_date
        self.assertTrue(first)
        seq.action_toggle_enabled()
        seq.action_toggle_enabled()
        self.assertEqual(seq.start_date, first, "Pas de rattrapage à la réactivation.")

    def test_activation_refused_without_active_step(self):
        seq = self.seq.copy({'name': 'Vide'})
        with self.assertRaises(UserError):
            seq.action_toggle_enabled()

    def test_no_entry_for_client_tag(self):
        contact = self._contact('tagged@example.com')
        contact.tag_ids = [(4, self.client_cat.id)]
        self.seq._enroll_new_contacts(self.now)
        self.assertFalse(self.Enr.search([('email', '=', 'tagged@example.com')]))

    def test_no_entry_for_buyer(self):
        self._confirm_order('buyer@example.com')
        self.assertFalse(self._enroll('buyer@example.com'))

    def test_no_entry_with_existing_offer(self):
        self.env['oski.welcome.offer'].sudo().create(
            {'email': 'hadoffer@example.com', 'state': 'expired'})
        self.assertFalse(self._enroll('hadoffer@example.com'))

    def test_no_entry_blacklisted_or_opted_out(self):
        self.env['mail.blacklist'].sudo()._add('black@example.com')
        self.assertFalse(self._enroll('black@example.com'))
        contact = self._contact('optout@example.com')
        contact.subscription_ids.filtered(lambda s: s.list_id == self.globale).opt_out = True
        self.seq._enroll_new_contacts(self.now)
        self.assertFalse(self.Enr.search([('email', '=', 'optout@example.com')]))

    def test_cron_ignores_disabled_sequence(self):
        self.seq.enabled = False
        self._contact('off@example.com')
        self.env['oski.automation.sequence']._cron_run()
        self.assertFalse(self.Enr.search([('email', '=', 'off@example.com')]))

    def test_profile_from_lists(self):
        tech = self._enroll('dev@example.com', lists=self.globale | self.tech_list)
        fonc = self._enroll('user@example.com')
        self.assertEqual(tech.profile, 'technique')
        self.assertEqual(fonc.profile, 'fonctionnel')


class TestSchedule(AutomationCase):

    def test_slot_is_10h_paris_including_dst(self):
        for base in (datetime(2027, 3, 27, 20, 0), datetime(2027, 10, 30, 20, 0)):
            slot = self.seq._slot(base, 1)
            local = slot.replace(tzinfo=timezone.utc).astimezone(PARIS)
            self.assertEqual((local.hour, local.minute), (10, 0))
            self.assertEqual(local.date(), (base + timedelta(days=1)).date())

    def test_full_schedule(self):
        enr = self._enroll('sched@example.com')
        enrolled_local = enr.enrolled_at.replace(tzinfo=timezone.utc).astimezone(PARIS).date()
        sent_days = []
        for n in range(1, 6):
            when = enr.next_send_at
            local = when.replace(tzinfo=timezone.utc).astimezone(PARIS)
            self.assertEqual(local.hour, 10)
            sent_days.append((local.date() - enrolled_local).days)
            self.seq._process_due(when)
            self.assertEqual(enr.step, n)
        self.assertEqual(sent_days, [1, 3, 5, 7, 9])
        self.assertEqual(enr.state, 'done')
        self.assertEqual(len(enr.mailing_ids), 5)

    def test_test_mode_minutes_per_day(self):
        self.seq.test_minutes_per_day = 2
        enr = self._enroll('fast@example.com')
        self.assertEqual(enr.next_send_at, self.now + timedelta(minutes=2))

    def test_day_change_moves_schedule(self):
        """Les jours se lisent dans les étapes, pas dans le code."""
        for sid in ('1_fonc', '1_tech'):
            self._step(sid).day = 2
        enr = self._enroll('day2@example.com')
        local = enr.next_send_at.replace(tzinfo=timezone.utc).astimezone(PARIS).date()
        enrolled_local = enr.enrolled_at.replace(tzinfo=timezone.utc).astimezone(PARIS).date()
        self.assertEqual((local - enrolled_local).days, 2)

    def test_disabled_step_is_skipped(self):
        self._step('2_fonc').active = False
        enr = self._enroll('skip@example.com')
        sent = self.seq._process_due(enr.next_send_at)            # J+1
        self.assertEqual(list(sent), [self._step('1_fonc')])
        sent = self.seq._process_due(enr.next_send_at)            # J+3 : sautée côté fonc.
        self.assertFalse(sent)
        sent = self.seq._process_due(enr.next_send_at)            # J+5
        self.assertEqual(list(sent), [self._step('3_fonc')])
        self.assertEqual(enr.step, 2)

    def test_missing_variant_falls_back_to_common(self):
        step = self._step('2_tech')
        step.variant = 'all'
        enr = self._enroll('fallback@example.com')
        self._run_until(enr, 1)
        sent = self.seq._process_due(enr.next_send_at)
        self.assertEqual(list(sent), [self._step('2_fonc')], "La variante du profil passe avant la commune.")


class TestSending(AutomationCase):

    def test_send_creates_mailing_for_due_contacts_only(self):
        enr = self._enroll('due@example.com')
        other = self._enroll('notdue@example.com')
        other.next_send_at = enr.next_send_at + timedelta(days=1)
        sent = self.seq._process_due(enr.next_send_at)
        step = self._step('1_fonc')
        self.assertEqual(list(sent), [step])
        mailing = sent[step]
        self.assertEqual(mailing.campaign_id, self.env.ref('oski_automation.utm_campaign_welcome'))
        self.assertEqual(mailing.oski_automation_step_id, step)
        self.assertFalse(mailing.oski_automation_template)
        traces = self.env['mailing.trace'].search([('mass_mailing_id', '=', mailing.id)])
        self.assertEqual(traces.mapped('email'), ['due@example.com'])
        self.assertEqual(other.step, 0)
        template = step.mailing_id
        self.assertFalse(template.active)
        self.assertTrue(template.oski_automation_template)
        self.assertEqual(template.mailing_domain, "[('id', '=', 0)]")
        self.assertEqual(step.sent_count, 1)

    def test_variants_grouped_by_profile(self):
        f = self._enroll('f@example.com')
        t = self._enroll('t@example.com', lists=self.globale | self.tech_list)
        t.next_send_at = f.next_send_at
        sent = self.seq._process_due(f.next_send_at)
        self.assertEqual(set(sent), {self._step('1_fonc'), self._step('1_tech')})

    def test_offer_step_activates_offer_and_renders_code(self):
        enr = self._enroll('offer@example.com')
        self._run_until(enr, 3)
        self.assertEqual(enr.offer_id.state, 'dormant')
        when = enr.next_send_at
        sent = self.seq._process_due(when)
        self.assertEqual(enr.step, 4)
        self.assertEqual(enr.offer_id.state, 'active')
        self.assertEqual(enr.offer_id.activated_at, when)
        self.assertEqual(enr.offer_id.deadline, when + timedelta(hours=72))
        contact = enr.contact_id
        code = enr.offer_id.coupon_id.code
        self.assertEqual(contact.oski_welcome_code, code)
        self.assertIn('/coupon/%s?r=/shop' % code, contact.oski_welcome_url)
        body = sent[self._step('4_all')]._render_field('body_html', contact.ids)[contact.id]
        self.assertIn(code, body)
        self.assertIn(format_deadline_fr(enr.offer_id.deadline), body)
        self.assertLess(enr.next_send_at, enr.offer_id.deadline, "Le rappel part avant l'échéance.")

    def test_template_refuses_list_sending(self):
        template = self._step('1_fonc').mailing_id
        for method in ('action_launch', 'action_put_in_queue', 'action_send_mail'):
            with self.assertRaises(UserError):
                getattr(template, method)()

    def test_format_deadline_fr(self):
        self.assertEqual(format_deadline_fr(datetime(2027, 12, 15, 9, 0)), 'mercredi 15 décembre à 10 h')


class TestExits(AutomationCase):

    def test_purchase_stops_sequence(self):
        enr = self._enroll('conv@example.com')
        self._run_until(enr, 2)
        order = self._confirm_order('conv@example.com')
        self.assertEqual(enr.state, 'converted')
        self.assertEqual(enr.order_id, order)
        self.assertFalse(self.seq._process_due(self.now + timedelta(days=30)))
        self.assertEqual(self._step('2_fonc').order_count, 1, "Vente attribuée au dernier courriel reçu.")
        self.assertEqual(self.seq.converted_count, 1)
        self.assertEqual(self.seq.revenue, order.amount_total)

    def test_client_tag_found_at_send_converts(self):
        enr = self._enroll('later@example.com')
        enr.contact_id.tag_ids = [(4, self.client_cat.id)]
        self.seq._process_due(enr.next_send_at)
        self.assertEqual(enr.state, 'converted')
        self.assertEqual(enr.step, 0)

    def test_unsubscribe_stops_sequence(self):
        enr = self._enroll('bye@example.com')
        enr.contact_id.subscription_ids.filtered(lambda s: s.list_id == self.globale).opt_out = True
        self.seq._process_due(enr.next_send_at)
        self.assertEqual(enr.state, 'stopped')

    def test_manual_stop(self):
        enr = self._enroll('manual@example.com')
        enr.action_stop()
        self.assertEqual(enr.state, 'stopped')
        self.assertFalse(enr.next_send_at)

    def test_reminder_skipped_when_offer_used(self):
        enr = self._enroll('used@example.com')
        self._run_until(enr, 4)
        enr.offer_id.state = 'used'
        self.seq._process_due(enr.next_send_at)
        self.assertEqual(enr.state, 'converted')
        self.assertEqual(enr.step, 4)

    def test_reminder_skipped_when_offer_expired(self):
        enr = self._enroll('expired@example.com')
        self._run_until(enr, 4)
        enr.offer_id.state = 'expired'
        self.assertFalse(self.seq._process_due(enr.next_send_at))
        self.assertEqual(enr.state, 'done')
        self.assertEqual(enr.step, 4)


class TestCampaigns(AutomationCase):

    def _campaign(self, start, end):
        campaign = self.env['oski.promo.campaign'].create({
            'name': 'Campagne test', 'label_public': 'Test',
            'date_start': start, 'date_end': end})
        campaign.applied = True
        return campaign

    def test_campaign_suspends_offer_then_resumes(self):
        enr = self._enroll('camp@example.com')
        self._run_until(enr, 3)
        when = enr.next_send_at
        campaign = self._campaign(when + timedelta(days=3), when + timedelta(days=7))
        self.seq._process_due(when)
        self.assertEqual(enr.state, 'campaign')
        self.assertEqual(enr.offer_id.state, 'dormant')
        self.seq._resume_after_campaigns(campaign.date_end + timedelta(days=13))
        self.assertEqual(enr.state, 'campaign')
        resume_at = campaign.date_end + timedelta(days=15)
        self.seq._resume_after_campaigns(resume_at)
        self.assertEqual(enr.state, 'running')
        self.assertGreater(enr.next_send_at, resume_at)
        self.seq._process_due(enr.next_send_at)
        self.assertEqual(enr.step, 4)
        self.assertEqual(enr.offer_id.state, 'active')

    def test_far_campaign_does_not_block(self):
        enr = self._enroll('farcamp@example.com')
        self._run_until(enr, 3)
        when = enr.next_send_at
        self._campaign(when + timedelta(days=30), when + timedelta(days=35))
        self.seq._process_due(when)
        self.assertEqual(enr.step, 4)

    def test_postponed_after_mass_mailing_max_three_times(self):
        enr = self._enroll('busy@example.com')
        other = self.env['mailing.mailing'].create({
            'subject': 'Campagne', 'mailing_model_id': self.env.ref('mass_mailing.model_mailing_list').id,
            'contact_list_ids': [(6, 0, self.globale.ids)]})

        def trace(when):
            self.env['mailing.trace'].create({
                'mass_mailing_id': other.id, 'model': 'mailing.contact',
                'res_id': enr.contact_id.id, 'email': 'busy@example.com',
                'sent_datetime': when - timedelta(hours=2), 'trace_status': 'sent'})

        first = enr.next_send_at
        for i in range(1, 4):
            when = enr.next_send_at
            trace(when)
            self.seq._process_due(when)
            self.assertEqual(enr.step, 0)
            self.assertEqual(enr.postpone_count, i)
            self.assertEqual(enr.next_send_at, first + timedelta(days=i))
        when = enr.next_send_at
        trace(when)
        self.seq._process_due(when)
        self.assertEqual(enr.step, 1, "Après 3 reports, le courriel part.")
        self.assertEqual(enr.postpone_count, 0)

    def test_own_mailings_do_not_postpone(self):
        enr = self._enroll('own@example.com')
        self.seq._process_due(enr.next_send_at)
        self.seq._process_due(enr.next_send_at)
        self.assertEqual(enr.step, 2)


class TestInterface(AutomationCase):

    def test_welcome_sequence_shipped_disabled_with_8_mails(self):
        # Données d'installation (le setUpClass l'active pour les autres tests).
        data = self.env['ir.model.data']._xmlid_lookup('oski_automation.sequence_welcome')
        self.assertTrue(data)
        steps = self.seq.with_context(active_test=False).step_ids
        self.assertEqual(len(steps), 8)
        self.assertEqual(sorted(set(steps.mapped('day'))), [1, 3, 5, 7, 9])
        self.assertEqual(steps.filtered('activates_offer'), self._step('4_all'))
        self.assertEqual(steps.filtered('offer_reminder'), self._step('5_all'))
        self.assertTrue(all(s.mailing_id.oski_automation_template for s in steps))

    def test_new_step_gets_its_own_template(self):
        step = self.env['oski.automation.step'].create({
            'sequence_id': self.seq.id, 'name': 'J+12 témoignage', 'day': 12})
        self.assertTrue(step.mailing_id)
        self.assertFalse(step.mailing_id.active)
        self.assertTrue(step.mailing_id.oski_automation_template)
        self.assertEqual(step.mailing_id.subject, 'J+12 témoignage')
        step.subject = 'Nouvel objet'
        self.assertEqual(step.mailing_id.subject, 'Nouvel objet')

    def test_edit_action_opens_reduced_editor(self):
        action = self._step('4_all').action_edit_mail()
        self.assertEqual(action['res_model'], 'mailing.mailing')
        self.assertEqual(action['res_id'], self._step('4_all').mailing_id.id)
        self.assertEqual(action['views'][0][0],
                         self.env.ref('oski_automation.mailing_template_view_form').id)
        arch = self.env.ref('oski_automation.mailing_template_view_form').arch
        self.assertNotIn('action_launch', arch)
        self.assertNotIn('action_put_in_queue', arch)

    def test_preview_uses_sample_code(self):
        self._contact('anybody@example.com')
        action = self._step('4_all').action_preview()
        preview = self.env['oski.automation.preview'].browse(action['res_id'])
        self.assertIn(SAMPLE_CODE, preview.body)
        self.assertIn('Votre code', preview.subject)

    def test_preview_uses_real_code_when_enrolled(self):
        enr = self._enroll('real@example.com')
        action = self._step('4_all').action_preview()
        preview = self.env['oski.automation.preview'].browse(action['res_id'])
        self.assertEqual(preview.contact_id, enr.contact_id)
        self.assertIn(enr.coupon_code, preview.body)

    def test_send_test_renders_sample(self):
        self._contact('sample@example.com')
        action = self._step('4_all').action_send_test()
        wizard = self.env['mailing.mailing.test'].with_context(action['context']).create(
            {'email_to': 'moi@example.com'})
        # Le courriel de test est supprimé juste après l'envoi : on le lit au départ.
        captured = []
        MailMail = type(self.env['mail.mail'])

        def fake_send(mails, *args, **kwargs):
            captured.extend((m.email_to, m.subject, str(m.body_html)) for m in mails)
        self.patch(MailMail, 'send', fake_send)
        wizard.send_mail_test()
        self.assertEqual(len(captured), 1)
        email_to, subject, body = captured[0]
        self.assertEqual(email_to, 'moi@example.com')
        self.assertIn('[TEST]', subject)
        self.assertIn(SAMPLE_CODE, body)

    def test_shipped_templates_linked_to_their_step(self):
        for step in self.seq.with_context(active_test=False).step_ids:
            self.assertEqual(step.mailing_id.oski_automation_step_id, step)

    def test_bodies_are_editable_and_unsubscribable(self):
        """Sans .o_mail_wrapper_td l'éditeur verrouille le corps ; sans
        /unsubscribe_from_list le courriel n'a pas de lien de désinscription."""
        new = self.env['oski.automation.step'].create({
            'sequence_id': self.seq.id, 'name': 'Nouvelle', 'day': 20})
        for step in self.seq.with_context(active_test=False).step_ids | new:
            for body in (step.mailing_id.body_arch, step.mailing_id.body_html):
                self.assertIn('o_mail_wrapper_td', body, step.name)
                self.assertIn('/unsubscribe_from_list', body, step.name)

    def test_sender_is_sequence_or_company_never_odoobot(self):
        self.env.company.email = 'contact@odooskills.test'
        enr = self._enroll('sender@example.com')
        mailing = list(self.seq._process_due(enr.next_send_at).values())[0]
        self.assertIn('contact@odooskills.test', mailing.email_from)
        self.assertNotIn('odoobot', (mailing.email_from or '').lower())
        self.seq.email_from = 'OdooSkills <news@odooskills.test>'
        step = self._step('4_all')
        step.action_send_test()
        self.assertEqual(step.mailing_id.email_from, 'OdooSkills <news@odooskills.test>')

    def test_sample_deadline_at_send_hour(self):
        contact = self._contact('hour@example.com').with_context(oski_automation_sample=True)
        self.assertTrue(contact.oski_welcome_deadline_fmt.endswith('à 10 h'))

    def test_coupon_links_are_not_fetched(self):
        title = self.env['link.tracker']._get_title_from_url('https://odooskills.com/coupon/OSK-1234?r=/shop')
        self.assertEqual(title, "Appliquer le code de bienvenue")

    def test_shipped_mails_are_final_texts(self):
        contact = self._contact('final@example.com').with_context(oski_automation_sample=True)
        for step in self.seq.with_context(active_test=False).step_ids:
            mailing = step.mailing_id
            self.assertTrue(mailing.preview, step.name)
            self.assertNotIn('BROUILLON', mailing.body_html, step.name)
            body = mailing.with_context(oski_automation_sample=True)._render_field(
                'body_html', contact.ids, compute_lang=False)[contact.id]
            self.assertNotIn('<t ', body, step.name)
            self.assertEqual(body.count('btn btn-primary'), 1, "Un seul bouton : %s" % step.name)
            if step.day < 7:
                # Pas de prix avant l'offre.
                self.assertNotIn('€', body, step.name)

    def _pack(self, **vals):
        ebooks = self.env['oski.ebook'].create([
            {'code': code, 'name': code, 'partner_category_id': self.client_cat.id}
            for code in ('ZZ7', 'ZZ8')])
        return self.env['product.template'].create({
            'name': 'Pack de test (ebook)', 'type': 'service', 'is_published': True,
            'website_sequence': -100, 'ebook_ids': [(6, 0, ebooks.ids)],
            'oski_price_regular': 79.0, 'oski_price_launch': 59.0, **vals})

    def test_prices_start_from_the_price_really_paid(self):
        """Le code s'applique au prix du panier (59), pas au prix barré (79)."""
        self._pack()
        contact = self._contact('price@example.com').with_context(oski_automation_sample=True)
        self.assertEqual(contact.oski_welcome_pack_price, '41,30\u00a0€')
        self.assertEqual(contact.oski_welcome_pack_regular, '59\u00a0€')
        self.assertIn('41,30', contact.oski_welcome_prices)
        self.assertNotIn('55,30', contact.oski_welcome_prices)
        mailing = self._step('4_all').mailing_id.with_context(oski_automation_sample=True)
        body = mailing._render_field('body_html', contact.ids, compute_lang=False)[contact.id]
        self.assertIn('Pack de test</td>', body, "Le tableau doit être rendu, pas échappé.")

    def test_prices_ignore_unpublished_products(self):
        self._pack(is_published=False)
        contact = self._contact('unpub@example.com')
        self.assertNotIn('Pack de test', contact.oski_welcome_prices or '')

    def test_offer_sent_to_several_contacts_at_once(self):
        """Chacun reçoit son propre code quand l'offre part à plusieurs inscrits."""
        for email in ('lot1@example.com', 'lot2@example.com'):
            self._contact(email)
        self.seq._enroll_new_contacts(self.now)
        enrs = self.Enr.search([('email', 'in', ('lot1@example.com', 'lot2@example.com'))])
        self.assertEqual(len(enrs), 2)
        sent = {}
        while enrs[0].step < 4:
            sent = self.seq._process_due(enrs[0].next_send_at)
        mailing = sent[self._step('4_all')]
        traces = self.env['mailing.trace'].search([('mass_mailing_id', '=', mailing.id)])
        self.assertEqual(len(traces), 2)
        bodies = mailing._render_field('body_html', enrs.contact_id.ids, compute_lang=False)
        for enr in enrs:
            other = enrs - enr
            self.assertIn('/coupon/%s' % enr.coupon_code, bodies[enr.contact_id.id])
            self.assertNotIn(other.coupon_code, bodies[enr.contact_id.id])

    def test_sending_does_not_notify_the_responsible(self):
        """Pas de « Vous avez été assigné à… » à chaque envoi automatique."""
        self._contact('notif@example.com')
        self.seq._enroll_new_contacts(self.now)
        enr = self.Enr.search([('email', '=', 'notif@example.com')])
        mailing = list(self.seq._process_due(enr.next_send_at).values())[0]
        self.env.flush_all()
        self.assertEqual(mailing.user_id, self.env.ref('base.user_admin'))
        notified = self.env['mail.message'].search([
            ('model', '=', 'mailing.mailing'), ('res_id', '=', mailing.id),
            ('partner_ids', 'in', mailing.user_id.partner_id.ids)])
        self.assertFalse(notified)
