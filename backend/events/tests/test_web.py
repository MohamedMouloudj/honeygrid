from django.test import TestCase
from django.urls import reverse

from accounts.models import User


class WebTests(TestCase):
    def test_dashboard_requires_login(self):
        r = self.client.get("/")
        self.assertRedirects(r, "/accounts/login/?next=/", fetch_redirect_response=False)

    def test_login_then_dashboard_and_logout(self):
        User.objects.create_user("analyst", password="pw-12345-x")
        self.assertTrue(self.client.login(username="analyst", password="pw-12345-x"))
        r = self.client.get("/")
        self.assertContains(r, "HoneyGrid")
        self.assertContains(r, "/api/docs/")
        self.assertEqual(self.client.post(reverse("logout")).status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_login_page_renders(self):
        self.assertContains(self.client.get("/accounts/login/"), "Log in")
