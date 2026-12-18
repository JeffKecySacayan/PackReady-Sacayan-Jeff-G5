from django.test import TestCase

# Create your tests here.
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from .forms import ListItemForm, PackingListForm
from .models import Category, ListItem, PackingList, Trip, TripType


def future(days):
    return timezone.localdate() + timedelta(days=days)


class PackingTestBase(TestCase):
    """Creates two travelers, one admin and some starter records."""

    @classmethod
    def setUpTestData(cls):
        cls.password = "StrongPass#2026"
        cls.alice = User.objects.create_user(
            "alice", "alice@example.com", cls.password, role=User.Role.TRAVELER
        )
        cls.bob = User.objects.create_user(
            "bob", "bob@example.com", cls.password, role=User.Role.TRAVELER
        )
        cls.admin = User.objects.create_user(
            "admin1", "admin1@example.com", cls.password, role=User.Role.ADMIN
        )
        cls.beach, _ = TripType.objects.get_or_create(name="Beach")
        cls.clothes, _ = Category.objects.get_or_create(name="Clothes")

        cls.alice_trip = Trip.objects.create(
            user=cls.alice, trip_type=cls.beach, destination="Boracay",
            start_date=future(10), end_date=future(14),
        )
        cls.alice_list = PackingList.objects.create(
            user=cls.alice, name="Beach list", trip=cls.alice_trip
        )
        cls.alice_item = ListItem.objects.create(
            packing_list=cls.alice_list, name="Sunscreen", quantity=2, category=cls.clothes
        )

        cls.bob_trip = Trip.objects.create(
            user=cls.bob, trip_type=cls.beach, destination="Cebu",
            start_date=future(20), end_date=future(22),
        )
        cls.bob_list = PackingList.objects.create(user=cls.bob, name="Bob list", trip=cls.bob_trip)
        cls.bob_item = ListItem.objects.create(packing_list=cls.bob_list, name="Passport")

    def login_as(self, user):
        self.assertTrue(self.client.login(username=user.username, password=self.password))


# ---------- Valid input ----------

class ValidInputTests(PackingTestBase):
    def test_traveler_can_create_trip(self):
        self.login_as(self.alice)
        response = self.client.post(reverse("packing:trip_create"), {
            "destination": "  Siargao  ",
            "trip_type": self.beach.pk,
            "start_date": future(30).isoformat(),
            "end_date": future(33).isoformat(),
        }, follow=True)
        trip = Trip.objects.get(destination="Siargao")  # whitespace is trimmed
        self.assertEqual(trip.user, self.alice)  # record is linked to the creator
        self.assertContains(response, "Trip to Siargao created.")

    def test_traveler_can_create_list_and_add_item(self):
        self.login_as(self.alice)
        response = self.client.post(reverse("packing:list_create"), {
            "name": "Camping list", "trip": self.alice_trip.pk,
        })
        new_list = PackingList.objects.get(name="Camping list")
        self.assertRedirects(response, reverse("packing:list_detail", args=[new_list.pk]))
        self.assertEqual(new_list.user, self.alice)

        response = self.client.post(reverse("packing:list_detail", args=[new_list.pk]), {
            "name": "Tent", "quantity": 1, "category": self.clothes.pk,
        }, follow=True)
        self.assertContains(response, "Tent added to the list.")
        self.assertEqual(new_list.items.count(), 1)

    def test_toggle_marks_item_packed_and_progress_updates(self):
        self.login_as(self.alice)
        response = self.client.post(reverse("packing:item_toggle", args=[self.alice_item.pk]), follow=True)
        self.alice_item.refresh_from_db()
        self.assertTrue(self.alice_item.is_packed)
        self.assertContains(response, "Sunscreen marked as packed.")
        self.assertEqual(self.alice_list.progress_percent, 100)

    def test_editing_an_old_trip_without_changing_the_start_date_is_allowed(self):
        old_trip = Trip.objects.create(
            user=self.alice, trip_type=self.beach, destination="Old trip",
            start_date=future(-10), end_date=future(-8),
        )
        self.login_as(self.alice)
        self.client.post(reverse("packing:trip_edit", args=[old_trip.pk]), {
            "destination": "Old trip renamed", "trip_type": self.beach.pk,
            "start_date": old_trip.start_date.isoformat(), "end_date": old_trip.end_date.isoformat(),
        })
        old_trip.refresh_from_db()
        self.assertEqual(old_trip.destination, "Old trip renamed")

    def test_traveler_can_delete_own_list_after_confirmation(self):
        self.login_as(self.alice)
        url = reverse("packing:list_delete", args=[self.alice_list.pk])
        self.client.get(url)  # confirmation page only, nothing deleted
        self.assertTrue(PackingList.objects.filter(pk=self.alice_list.pk).exists())
        self.client.post(url)
        self.assertFalse(PackingList.objects.filter(pk=self.alice_list.pk).exists())


# ---------- Invalid input and business rules ----------

class InvalidInputTests(PackingTestBase):
    def post_trip(self, **overrides):
        data = {
            "destination": "Palawan", "trip_type": self.beach.pk,
            "start_date": future(5).isoformat(), "end_date": future(7).isoformat(),
        }
        data.update(overrides)
        return self.client.post(reverse("packing:trip_create"), data)

    def test_trip_end_date_before_start_date_is_rejected(self):
        self.login_as(self.alice)
        response = self.post_trip(start_date=future(9).isoformat(), end_date=future(5).isoformat())
        self.assertEqual(response.status_code, 200)  # form shown again with errors
        self.assertContains(response, "End date cannot be before the start date.")
        self.assertFalse(Trip.objects.filter(destination="Palawan").exists())

    def test_trip_start_date_in_the_past_is_rejected(self):
        self.login_as(self.alice)
        response = self.post_trip(start_date=future(-3).isoformat(), end_date=future(2).isoformat())
        self.assertContains(response, "Start date cannot be in the past.")
        self.assertFalse(Trip.objects.filter(destination="Palawan").exists())

    def test_trip_with_blank_destination_is_rejected(self):
        self.login_as(self.alice)
        response = self.post_trip(destination="   ")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Trip.objects.filter(user=self.alice).count(), 1)

    def test_duplicate_list_name_is_rejected_ignoring_case(self):
        self.login_as(self.alice)
        response = self.client.post(reverse("packing:list_create"), {"name": "BEACH LIST"})
        self.assertContains(response, "You already have a packing list with this name.")
        self.assertEqual(PackingList.objects.filter(user=self.alice).count(), 1)

    def test_item_quantity_must_be_between_1_and_99(self):
        self.login_as(self.alice)
        url = reverse("packing:list_detail", args=[self.alice_list.pk])
        for bad_quantity in (0, -2, 100):
            self.client.post(url, {"name": "Hat", "quantity": bad_quantity})
        self.assertFalse(ListItem.objects.filter(name="Hat").exists())

    def test_duplicate_item_name_on_same_list_is_rejected(self):
        self.login_as(self.alice)
        response = self.client.post(
            reverse("packing:list_detail", args=[self.alice_list.pk]),
            {"name": "sunscreen", "quantity": 1},
        )
        self.assertContains(response, "This item is already on the list.")
        self.assertEqual(self.alice_list.items.count(), 1)

    def test_list_form_only_accepts_own_trips(self):
        form = PackingListForm({"name": "Sneaky", "trip": self.bob_trip.pk}, user=self.alice)
        self.assertFalse(form.is_valid())
        self.assertIn("trip", form.errors)

    def test_item_form_rejects_blank_name(self):
        form = ListItemForm({"name": "  ", "quantity": 1}, packing_list=self.alice_list)
        self.assertFalse(form.is_valid())

    def test_models_validate_before_saving(self):
        bad_trip = Trip(
            user=self.alice, trip_type=self.beach, destination="Bad",
            start_date=future(5), end_date=future(1),
        )
        with self.assertRaises(ValidationError):
            bad_trip.save()
        with self.assertRaises(ValidationError):
            ListItem(packing_list=self.alice_list, name="Zero", quantity=0).save()


# ---------- Login required ----------

class LoginRequiredTests(PackingTestBase):
    def test_anonymous_users_are_sent_to_the_login_page(self):
        urls = [
            reverse("packing:trip_list"),
            reverse("packing:trip_create"),
            reverse("packing:list_index"),
            reverse("packing:list_create"),
            reverse("packing:list_detail", args=[self.alice_list.pk]),
            reverse("packing:item_edit", args=[self.alice_item.pk]),
            reverse("packing:admin_list_index"),
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertRedirects(
                response, f"{reverse('accounts:login')}?next={url}", msg_prefix=url
            )

    def test_anonymous_post_cannot_change_data(self):
        self.client.post(reverse("packing:item_toggle", args=[self.alice_item.pk]))
        self.alice_item.refresh_from_db()
        self.assertFalse(self.alice_item.is_packed)


# ---------- Blocked access to another user's records ----------

class BlockedAccessTests(PackingTestBase):
    def test_traveler_cannot_open_another_users_list(self):
        self.login_as(self.alice)
        response = self.client.get(reverse("packing:list_detail", args=[self.bob_list.pk]))
        self.assertEqual(response.status_code, 404)

    def test_traveler_cannot_edit_or_delete_another_users_trip(self):
        self.login_as(self.alice)
        edit = self.client.post(reverse("packing:trip_edit", args=[self.bob_trip.pk]), {
            "destination": "Hacked", "trip_type": self.beach.pk,
            "start_date": future(40).isoformat(), "end_date": future(41).isoformat(),
        })
        delete = self.client.post(reverse("packing:trip_delete", args=[self.bob_trip.pk]))
        self.assertEqual(edit.status_code, 404)
        self.assertEqual(delete.status_code, 404)
        self.bob_trip.refresh_from_db()
        self.assertEqual(self.bob_trip.destination, "Cebu")

    def test_traveler_cannot_toggle_edit_or_delete_another_users_item(self):
        self.login_as(self.alice)
        toggle = self.client.post(reverse("packing:item_toggle", args=[self.bob_item.pk]))
        edit = self.client.get(reverse("packing:item_edit", args=[self.bob_item.pk]))
        delete = self.client.post(reverse("packing:item_delete", args=[self.bob_item.pk]))
        self.assertEqual({toggle.status_code, edit.status_code, delete.status_code}, {404})
        self.bob_item.refresh_from_db()
        self.assertFalse(self.bob_item.is_packed)

    def test_traveler_cannot_add_items_to_another_users_list(self):
        self.login_as(self.alice)
        response = self.client.post(
            reverse("packing:list_detail", args=[self.bob_list.pk]), {"name": "Intruder", "quantity": 1}
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(ListItem.objects.filter(name="Intruder").exists())

    def test_admin_is_blocked_from_traveler_pages(self):
        self.login_as(self.admin)
        self.assertEqual(self.client.get(reverse("packing:trip_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("packing:list_create")).status_code, 403)

    def test_admin_can_view_a_list_but_not_change_it(self):
        self.login_as(self.admin)
        url = reverse("packing:list_detail", args=[self.alice_list.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {"name": "Admin item", "quantity": 1}).status_code, 403)
        self.assertFalse(ListItem.objects.filter(name="Admin item").exists())

    def test_traveler_cannot_open_the_admin_overview(self):
        self.login_as(self.alice)
        self.assertEqual(self.client.get(reverse("packing:admin_list_index")).status_code, 403)


# ---------- Safe request methods, CSRF and error pages ----------

class SecurityAndErrorPageTests(PackingTestBase):
    def test_toggle_and_item_delete_do_not_accept_get(self):
        self.login_as(self.alice)
        self.assertEqual(self.client.get(reverse("packing:item_toggle", args=[self.alice_item.pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse("packing:item_delete", args=[self.alice_item.pk])).status_code, 405)
        self.assertTrue(ListItem.objects.filter(pk=self.alice_item.pk).exists())

    def test_deleting_a_trip_needs_a_post_after_the_confirmation_page(self):
        self.login_as(self.alice)
        url = reverse("packing:trip_delete", args=[self.alice_trip.pk])
        self.assertContains(self.client.get(url), "Delete this trip?")
        self.assertTrue(Trip.objects.filter(pk=self.alice_trip.pk).exists())
        self.client.post(url)
        self.assertFalse(Trip.objects.filter(pk=self.alice_trip.pk).exists())
        self.alice_list.refresh_from_db()  # the list is kept but unlinked
        self.assertIsNone(self.alice_list.trip)

    def test_post_without_csrf_token_is_rejected(self):
        strict_client = Client(enforce_csrf_checks=True)
        strict_client.login(username="alice", password=self.password)
        response = strict_client.post(reverse("packing:trip_create"), {"destination": "No token"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Trip.objects.filter(destination="No token").exists())

    def test_unknown_ids_and_urls_show_the_custom_404_page(self):
        self.login_as(self.alice)
        for url in ("/packing/lists/999999/", "/packing/trips/999999/edit/", "/no-such-page/"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 404, url)
            self.assertTemplateUsed(response, "404.html")

    def test_custom_500_page_renders_without_a_traceback(self):
        html = render_to_string("500.html")
        self.assertIn("500", html)
        self.assertNotIn("Traceback", html)