from django.test import TestCase

# Create your tests here.
import io
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import User


def make_image(fmt="PNG", pad_to=0):
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buffer, fmt)
    data = buffer.getvalue()
    if pad_to:
        data += b"\0" * (pad_to - len(data))
    return data


class RegistrationAndLoginTests(TestCase):
    password = "StrongPass#2026"

    def register(self, **overrides):
        data = {
            "first_name": "Jane", "last_name": "Doe", "username": "jane",
            "email": "jane@example.com", "contact_number": "09171234567",
            "password1": self.password, "password2": self.password,
        }
        data.update(overrides)
        return self.client.post(reverse("accounts:register"), data)

    def test_valid_registration_creates_a_traveler_with_a_hashed_password(self):
        response = self.register()
        self.assertRedirects(response, reverse("accounts:login"))
        user = User.objects.get(username="jane")
        self.assertEqual(user.role, User.Role.TRAVELER)
        self.assertNotEqual(user.password, self.password)
        self.assertTrue(user.check_password(self.password))

    def test_registration_rejects_duplicate_email_and_password_mismatch(self):
        self.register()
        duplicate = self.register(username="jane2")
        self.assertContains(duplicate, "An account with this email already exists.")
        mismatch = self.register(username="jane3", email="jane3@example.com", password2="Different#2026")
        self.assertEqual(mismatch.status_code, 200)
        self.assertFalse(User.objects.filter(username="jane3").exists())

    def test_login_with_wrong_password_shows_an_error(self):
        User.objects.create_user("sam", "sam@example.com", self.password)
        response = self.client.post(reverse("accounts:login"), {"username": "sam", "password": "wrong"}, follow=True)
        self.assertContains(response, "Invalid username or password.")

    def test_each_role_lands_on_its_own_dashboard(self):
        User.objects.create_user("trav", "t@example.com", self.password, role=User.Role.TRAVELER)
        User.objects.create_user("adm", "a@example.com", self.password, role=User.Role.ADMIN)
        self.client.login(username="trav", password=self.password)
        self.assertRedirects(self.client.get(reverse("accounts:dashboard")), reverse("accounts:traveler_dashboard"))
        self.client.login(username="adm", password=self.password)
        self.assertRedirects(self.client.get(reverse("accounts:dashboard")), reverse("accounts:admin_dashboard"))

    def test_dashboards_are_blocked_for_the_wrong_role_and_for_visitors(self):
        User.objects.create_user("trav", "t@example.com", self.password, role=User.Role.TRAVELER)
        User.objects.create_user("adm", "a@example.com", self.password, role=User.Role.ADMIN)
        admin_url, traveler_url = reverse("accounts:admin_dashboard"), reverse("accounts:traveler_dashboard")
        self.assertEqual(self.client.get(admin_url).status_code, 302)  # visitor goes to login
        self.client.login(username="trav", password=self.password)
        self.assertEqual(self.client.get(admin_url).status_code, 403)
        self.client.login(username="adm", password=self.password)
        self.assertEqual(self.client.get(traveler_url).status_code, 403)

    def test_logout_needs_post_and_ends_the_session(self):
        User.objects.create_user("sam", "sam@example.com", self.password)
        self.client.login(username="sam", password=self.password)
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        self.client.post(reverse("accounts:logout"))
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 302)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class ProfileTests(TestCase):
    password = "StrongPass#2026"

    def setUp(self):
        self.user = User.objects.create_user("sam", "sam@example.com", self.password, first_name="Sam", last_name="Lee")
        self.client.login(username="sam", password=self.password)

    def edit(self, **overrides):
        data = {"first_name": "Sam", "last_name": "Lee", "email": "sam@example.com", "contact_number": ""}
        data.update(overrides)
        return self.client.post(reverse("accounts:profile_edit"), data)

    def test_profile_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 302)

    def test_user_can_update_their_own_profile(self):
        self.edit(first_name="Samuel", contact_number="09171234567")
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.contact_number), ("Samuel", "09171234567"))

    def test_email_already_used_by_someone_else_is_rejected(self):
        User.objects.create_user("other", "other@example.com", self.password)
        response = self.edit(email="other@example.com")
        self.assertContains(response, "This email is already in use.")

    def test_profile_photo_rules(self):
        small_png = SimpleUploadedFile("me.png", make_image("PNG"), content_type="image/png")
        big_png = SimpleUploadedFile("big.png", make_image("PNG", pad_to=2 * 1024 * 1024 + 10), content_type="image/png")
        gif = SimpleUploadedFile("me.gif", make_image("GIF"), content_type="image/gif")
        self.assertContains(self.edit(profile_photo=big_png), "2 MB or smaller")
        self.assertContains(self.edit(profile_photo=gif), "JPG, PNG or WEBP")
        self.assertEqual(self.edit(profile_photo=small_png).status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.profile_photo)