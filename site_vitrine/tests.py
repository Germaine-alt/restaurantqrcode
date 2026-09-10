from django.core import mail
from django.test import TestCase, override_settings

from .views import contact


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    CONTACT_EMAIL="inbox@example.com",
    DEFAULT_FROM_EMAIL="no-reply@example.com",
)
class ContactViewTests(TestCase):
    def test_valid_contact_form_sends_email_and_redirects(self):
        response = self.client.post(
            "/contact/",
            {
                "nom": "Amina",
                "restaurant": "Le Baobab",
                "email": "amina@example.com",
                "message": "Je souhaite une démonstration.",
            },
        )

        self.assertRedirects(response, "/contact/")
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["inbox@example.com"])
        self.assertEqual(message.reply_to, ["amina@example.com"])
        self.assertIn("Je souhaite une démonstration.", message.body)

    def test_invalid_contact_form_does_not_send_email(self):
        response = self.client.post(
            "/contact/",
            {
                "nom": "",
                "email": "not-an-email",
                "message": "",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)
