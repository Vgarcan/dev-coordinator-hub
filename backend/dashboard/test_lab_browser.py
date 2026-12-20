"""Opt-in real Chrome proof of assignment, refresh, result and owner approval."""
import os
from pathlib import Path
import secrets
from unittest import skipUnless

from django.contrib.staticfiles.testing import StaticLiveServerTestCase

from .test_lab import LabSetup
from scripts.lab_worker import LabClient, run_once


@skipUnless(os.environ.get('DCH_LAB_BROWSER_TEST') == '1', 'Run in the browser verification stage')
class LabBrowserTests(LabSetup, StaticLiveServerTestCase):
    host = '127.0.0.1'

    def test_staff_assignment_and_review_in_browser(self):
        from playwright.sync_api import expect, sync_playwright

        password = secrets.token_urlsafe(24)
        self.owner.set_password(password)
        self.owner.save()
        evidence = Path(__file__).resolve().parents[1] / 'browser-evidence'
        evidence.mkdir(exist_ok=True)
        executable = os.environ.get('DCH_BROWSER_EXECUTABLE')
        options = {'executable_path': executable} if executable else {'channel': 'chrome'}
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(**options)
            page = browser.new_page(viewport={'width': 390, 'height': 844})
            page.route('**/*', lambda route: route.continue_()
                       if route.request.url.startswith(self.live_server_url + '/') else route.abort())
            page.goto(self.live_server_url + '/admin/login/?next=/')
            page.locator('#id_username').fill(self.owner.username)
            page.locator('#id_password').fill(password)
            page.get_by_role('button', name='Log in').click()
            page.get_by_role('link', name='Integration Lab · Assign work').click()
            expect(page.get_by_role('heading', name='Integration Lab')).to_be_visible()
            page.get_by_role('button', name='Approve & assign').click()
            expect(page.get_by_role('heading', name='Assignment detail · Queued')).to_be_visible()
            for width in (320, 390, 768, 1440):
                page.set_viewport_size({'width': width, 'height': 844})
                self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width)
            result = run_once(LabClient(self.live_server_url, self.token), simulate=True, emit=lambda _: None)
            self.assertEqual(result['state'], 'review')
            page.get_by_role('link', name='Refresh', exact=True).click()
            expect(page.get_by_text('Matches fixture')).to_be_visible()
            for width in (390, 1440):
                page.set_viewport_size({'width': width, 'height': 844})
                page.screenshot(path=str(evidence / f'lab-review-{width}.png'), full_page=True)
            page.get_by_role('button', name='Accept result').click()
            expect(page.get_by_role('heading', name='Assignment detail · Accepted')).to_be_visible()
            expect(page.locator('.dc-lab ol li').last).to_contain_text('accept')
            browser.close()
