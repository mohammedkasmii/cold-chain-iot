"""Phase 2: authentication, operators, acknowledgment, escalation and connectivity."""

from datetime import timedelta
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import get_resolver, reverse
from django.utils import timezone

from .escalation import roles_sollicites
from .models import Batch, Dht11, Incident, Operateur
from .services import DejaAcquitte, acquitter_incident, enregistrer_mesure
from .testing import FileDatabaseTestCase, NoNotifications, make_operator

PASSWORD = "Froid-7Lune-test"
ROLES = ["TECH", "MANAGER", "CEO"]
fast_passwords = override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])


def open_incident(count=1, temperature=9):
    for _ in range(count):
        enregistrer_mesure(temperature, 50)
    return Incident.objects.get(en_cours=True)


class AccessTests(NoNotifications, TestCase):
    # Every route that may answer an anonymous visitor, with the reason.
    PUBLIC = {
        "login": "needed to sign in",
        "logout": "POST only, ends the session",
        "service-worker": "static script, no data",
        "manifest": "static app description, no data",
        "dht-create": "used by the ESP8266, protected by X-Device-Key",
        "batch-detail": "opened by scanning a parcel's QR code, random code",
        "batch-qr": "image of that public address",
    }

    def urls(self):
        incident = Incident.objects.create(debut=timezone.now(), temperature_min=9, temperature_max=9)
        code = Batch.objects.create(name="Lot").code
        for pattern in get_resolver("DHT.urls").url_patterns:
            keys = pattern.pattern.converters
            yield pattern.name, reverse(pattern.name, kwargs={
                k: v for k, v in {"pk": incident.pk, "code": code}.items() if k in keys
            })

    def test_every_route_is_private_unless_listed(self):
        for name, url in self.urls():
            if name in self.PUBLIC:
                continue
            for method in ("get", "post"):
                with self.subTest(route=name, method=method):
                    response = getattr(self.client, method)(url)
                    if response.status_code == 302:
                        self.assertTrue(response["Location"].startswith(reverse("login")), response["Location"])
                    else:
                        self.assertEqual(response.status_code, 403)

    def test_public_pages_do_not_show_private_links_or_data(self):
        enregistrer_mesure(9, 50)
        batch = Batch.objects.create(name="Lot", start=timezone.now() - timedelta(hours=1))
        page = self.client.get(batch.get_absolute_url())
        self.assertContains(page, "Lot")
        self.assertNotContains(page, reverse("incidents"))
        self.assertNotContains(page, reverse("batch-list"))

    def test_batch_codes_are_not_guessable(self):
        self.assertGreaterEqual(len(Batch.objects.create(name="Lot").code), 8)

    def test_batch_list_is_for_staff(self):
        self.client.force_login(make_operator("TECH").user)
        self.assertEqual(self.client.get(reverse("batch-list")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("dashboard")), reverse("batch-list"))

    def test_device_can_still_post_without_a_session(self):
        response = Client(enforce_csrf_checks=True).post(
            reverse("dht-create"), {"temperature": 5, "humidity": 50}, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        self.assertIs(response.json()["alert"], False)


@fast_passwords
class LoginTests(TestCase):
    def setUp(self):
        self.operator = make_operator("TECH", "tech", PASSWORD)

    def login(self, password=PASSWORD, **data):
        return self.client.post(reverse("login"), {"username": "tech", "password": password, **data})

    def test_success_goes_to_dashboard_with_name_and_role(self):
        self.assertRedirects(self.login(), reverse("dashboard"))
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, "Tech")
        self.assertContains(page, "Technicien")
        self.assertContains(page, reverse("logout"))

    def test_next_is_followed_only_inside_the_site(self):
        self.assertRedirects(self.login(next=reverse("incidents")), reverse("incidents"))
        self.client.logout()
        self.assertRedirects(self.login(next="https://evil.example/"), reverse("dashboard"))

    def test_wrong_password(self):
        response = self.login("wrong")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'role="alert"')
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_csrf_is_required(self):
        response = Client(enforce_csrf_checks=True).post(reverse("login"), {"username": "tech", "password": PASSWORD})
        self.assertEqual(response.status_code, 403)

    def test_logout_is_post_only_and_ends_access(self):
        self.login()
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("login"))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)
        self.assertEqual(self.client.get(reverse("dashboard-data")).status_code, 403)

    def test_private_responses_are_never_stored(self):
        self.login()
        for name in ("dashboard", "incidents", "dashboard-data", "export-csv", "dht-list"):
            self.assertIn("no-store", self.client.get(reverse(name))["Cache-Control"], name)

    def test_service_worker_caches_only_static_files(self):
        script = self.client.get(reverse("service-worker")).content.decode()
        shell = script[script.index("const SHELL"):script.index("];")]
        paths = [line.strip(' ",') for line in shell.splitlines()[1:] if line.strip()]
        self.assertGreater(len(paths), 3)
        for path in paths:
            self.assertTrue(path.startswith("/static/"), path)


class OperatorModelTests(TestCase):
    def test_one_operator_per_role_in_database(self):
        make_operator("TECH")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_operator("TECH", "tech2")

    def test_admin_form_refuses_duplicate_role_and_hides_token(self):
        operator = make_operator("TECH")
        Operateur.objects.update(token_telegram="jeton-fictif")
        self.client.force_login(User.objects.create_superuser("root"))
        other = User.objects.create_user("autre")
        page = self.client.post(reverse("admin:DHT_operateur_add"),
                                {"user": other.pk, "role": "TECH", "telephone": "06"})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(Operateur.objects.count(), 1)
        url = reverse("admin:DHT_operateur_change", args=[operator.pk])
        self.assertNotContains(self.client.get(url), "jeton-fictif")
        self.client.post(url, {"user": operator.user_id, "role": "TECH", "telephone": "07"})
        operator.refresh_from_db()
        self.assertEqual((operator.telephone, operator.token_telegram), ("07", "jeton-fictif"))


@fast_passwords
class DemoAccountsTests(TestCase):
    def run_command(self):
        out = StringIO()
        call_command("create_demo_operators", stdout=out)
        return out.getvalue()

    def test_creates_three_then_changes_nothing(self):
        output = self.run_command()
        self.assertEqual(sorted(Operateur.objects.values_list("role", flat=True)), sorted(ROLES))
        self.assertFalse(User.objects.filter(is_staff=True).exists())
        password = next(line for line in output.splitlines() if "tech" in line).split()[-1]
        self.assertTrue(self.client.login(username="tech", password=password))
        before = list(User.objects.order_by("pk").values())
        self.assertNotIn(password, self.run_command())
        self.assertEqual(
            [{**u, "last_login": None} for u in User.objects.order_by("pk").values()],
            [{**u, "last_login": None} for u in before])

    def test_existing_account_is_left_alone(self):
        User.objects.create_user("tech", password=PASSWORD)
        self.run_command()
        self.assertFalse(Operateur.objects.filter(user__username="tech").exists())
        self.assertTrue(self.client.login(username="tech", password=PASSWORD))


class EscalationTests(SimpleTestCase):
    def test_thresholds(self):
        for count, expected in [(0, []), (1, ROLES[:1]), (3, ROLES[:1]), (4, ROLES[:2]), (6, ROLES[:2]),
                                (7, ROLES), (50, ROLES)]:
            self.assertEqual(roles_sollicites(count), expected, count)


class IncidentPagesTests(NoNotifications, TestCase):
    def setUp(self):
        super().setUp()
        self.operators = {role: make_operator(role) for role in ROLES}
        self.client.force_login(self.operators["TECH"].user)

    def test_user_without_profile_gets_403(self):
        incident = open_incident()
        self.client.force_login(User.objects.create_superuser("root"))
        for method, name, args in [
            ("get", "incidents", []), ("get", "incident-archive", []), ("get", "incident-detail", [incident.pk]),
            ("post", "incident-ack", [incident.pk]),
        ]:
            response = getattr(self.client, method)(reverse(name, args=args))
            self.assertContains(response, "Profil", status_code=403)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_counters(self):
        def counters():
            context = self.client.get(reverse("incidents")).context
            return context["ouverts"], context["clotures"]

        self.assertEqual(counters(), (0, 0))
        enregistrer_mesure(9, 50)
        self.assertEqual(counters(), (1, 0))
        enregistrer_mesure(5, 50)
        self.assertEqual(counters(), (0, 1))
        enregistrer_mesure(1, 50)
        self.assertEqual(counters(), (1, 1))

    def test_list_archive_and_details(self):
        closed = open_incident(3, 11)
        acquitter_incident(closed.pk, "TECH", "Porte <b>ouverte</b>")
        enregistrer_mesure(5, 50)
        current = open_incident(1, 1)
        page = self.client.get(reverse("incidents"))
        self.assertContains(page, "En cours")
        self.assertContains(page, "Clôturé")
        self.assertContains(page, "Technicien")
        archive = self.client.get(reverse("incident-archive"))
        self.assertEqual([i.pk for i in archive.context["page"]], [closed.pk])
        self.assertContains(archive, reverse("incident-detail", args=[closed.pk]))
        detail = self.client.get(reverse("incident-detail", args=[closed.pk]))
        self.assertEqual(detail.context["incident"].compteur, 3)  # final count kept
        self.assertContains(detail, "11,0")
        self.assertContains(detail, "Porte &lt;b&gt;ouverte&lt;/b&gt;")
        self.assertEqual(current.compteur, 1)  # the new sequence starts again
        self.assertEqual(self.client.get(reverse("incident-detail", args=[999])).status_code, 404)


class AcknowledgmentTests(NoNotifications, TestCase):
    def setUp(self):
        super().setUp()
        self.operators = {role: make_operator(role) for role in ROLES}
        self.incident = open_incident()

    def ack(self, as_role, message="Intervention prévue", **extra):
        self.client.force_login(self.operators[as_role].user)
        data = {"accuse": "on", "message": message, **extra}
        return self.client.post(reverse("incident-ack", args=[self.incident.pk]), data)

    def state(self):
        self.incident.refresh_from_db()
        i = self.incident
        return [(i.ack1, i.message1), (i.ack2, i.message2), (i.ack3, i.message3)]

    def test_each_role_fills_its_own_fields_only(self):
        """TP final §07, in its order, on an incident with a single measure."""
        empty = (False, "")
        self.assertRedirects(self.ack("TECH", "un"), reverse("incidents"))
        self.assertEqual(self.state(), [(True, "un"), empty, empty])
        self.ack("MANAGER", "deux")
        self.assertEqual(self.state(), [(True, "un"), (True, "deux"), empty])
        self.ack("CEO", "trois")
        self.assertEqual(self.state(), [(True, "un"), (True, "deux"), (True, "trois")])
        self.assertTrue(self.incident.en_cours)
        self.assertIsNone(self.incident.fin)

    def test_form_has_the_three_elements_of_the_december_tp(self):
        """22 December TP, step 2: box "Accusé de réception", field "Commentaire", button "Valider"."""
        self.client.force_login(self.operators["TECH"].user)
        for url in (reverse("incidents"), reverse("incident-detail", args=[self.incident.pk])):
            page = self.client.get(url)
            self.assertContains(page, '<input type="checkbox" name="accuse" required id="id_accuse">', html=True)
            self.assertContains(page, "Accusé de réception")
            self.assertContains(page, "Commentaire (optionnel)")
            self.assertContains(page, "Valider en tant que Technicien")

    def test_box_must_be_ticked(self):
        self.client.force_login(self.operators["TECH"].user)
        response = self.client.post(reverse("incident-ack", args=[self.incident.pk]), {"message": "Porte fermée"})
        self.assertContains(response, "Cochez « Accusé de réception »", status_code=400)
        self.assertContains(response, "Porte fermée", status_code=400)  # the comment is not lost
        self.assertEqual(self.state()[0], (False, ""))

    def test_role_sent_by_the_browser_is_ignored(self):
        self.ack("TECH", role="CEO", ack3="on", op="3", message3="x")
        self.assertEqual([a for a, _ in self.state()], [True, False, False])

    def test_second_acknowledgment_is_refused(self):
        self.ack("TECH", "premier")
        first_date = Incident.objects.get().ack1_le
        self.assertEqual(self.ack("TECH", "second").status_code, 403)
        self.assertEqual(self.state()[0], (True, "premier"))
        self.assertEqual(self.incident.ack1_le, first_date)

    def test_get_is_refused_and_changes_nothing(self):
        self.client.force_login(self.operators["TECH"].user)
        self.assertEqual(self.client.get(reverse("incident-ack", args=[self.incident.pk])).status_code, 405)
        self.assertFalse(self.state()[0][0])

    def test_csrf_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.operators["TECH"].user)
        response = client.post(reverse("incident-ack", args=[self.incident.pk]), {"message": "x"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.state()[0][0])

    def test_comment_is_optional_trimmed_and_limited(self):
        self.assertEqual(self.ack("TECH", "x" * 1001).status_code, 400)
        self.assertFalse(self.state()[0][0])
        self.ack("TECH", "   ")
        self.ack("MANAGER", "  ok  ")
        self.assertEqual(self.state()[:2], [(True, ""), (True, "ok")])

    def test_closed_incident_can_still_be_acknowledged(self):
        """TP final §01: "Les ACK sont indépendants de la clôture"."""
        enregistrer_mesure(5, 50)
        self.incident.refresh_from_db()
        end, duration = self.incident.fin, self.incident.duree
        self.ack("MANAGER")
        self.assertTrue(self.state()[1][0])
        self.assertEqual((self.incident.en_cours, self.incident.fin, self.incident.duree), (False, end, duration))

    def test_form_disappears_once_acknowledged(self):
        self.client.force_login(self.operators["TECH"].user)
        url = reverse("incident-ack", args=[self.incident.pk])
        self.assertContains(self.client.get(reverse("incidents")), f'action="{url}"')
        self.ack("TECH")
        self.assertNotContains(self.client.get(reverse("incidents")), f'action="{url}"')

    def test_acknowledgment_survives_escalation(self):
        self.ack("TECH", "vu")
        for _ in range(6):
            enregistrer_mesure(9, 50)
        self.assertEqual(self.state()[0], (True, "vu"))
        self.assertEqual(self.incident.compteur, 7)
        self.assertEqual([o["sollicite"] for o in self.incident.operateurs()], [True, True, True])

    def test_unknown_incident(self):
        self.client.force_login(self.operators["TECH"].user)
        self.assertEqual(self.client.post(reverse("incident-ack", args=[999])).status_code, 404)


class ConcurrentAcknowledgmentTests(FileDatabaseTestCase):
    def test_only_one_of_eight_simultaneous_acknowledgments_wins(self):
        pk = self.in_thread(lambda: open_incident().pk)[0]

        def job(n):
            def send():
                try:
                    acquitter_incident(pk, "TECH", f"message {n}")
                    return n
                except DejaAcquitte:
                    return None
            return send

        winners = [n for n in self.together([job(n) for n in range(8)]) if n is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.in_thread(lambda: Incident.objects.get().message1)[0], f"message {winners[0]}")

    def test_measures_and_acknowledgments_at_the_same_time(self):
        pk = self.in_thread(lambda: open_incident().pk)[0]
        self.together(
            [lambda role=role: acquitter_incident(pk, role, role) for role in ROLES]
            + [lambda: enregistrer_mesure(9, 50) and None] * 5
            + [lambda: enregistrer_mesure(5, 50) and None])
        incident = self.in_thread(lambda: Incident.objects.get(pk=pk))[0]
        self.assertEqual([incident.message1, incident.message2, incident.message3], ROLES)
        self.assertFalse(incident.en_cours)


class DashboardIncidentTests(NoNotifications, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_user("lecteur"))

    def data(self):
        return self.client.get(reverse("dashboard-data")).json()

    def test_escalation_at_1_4_and_7(self):
        self.assertIsNone(self.data()["incident"])
        solicited = {}
        for count in range(1, 8):
            enregistrer_mesure(9, 50)
            incident = self.data()["incident"]
            self.assertEqual(incident["count"], count)
            solicited[count] = [o["role"] for o in incident["operators"] if o["solicited"]]
        self.assertEqual([len(solicited[n]) for n in range(1, 8)], [1, 1, 1, 2, 2, 2, 3])

    def test_fresh_abnormal_reading(self):
        enregistrer_mesure(9.7, 50)
        data = self.data()
        self.assertTrue(data["sensor_online"])
        self.assertEqual(data["latest"]["compliance"], "high")
        self.assertIsNotNone(data["incident"])

    def test_offline_sensor_keeps_the_incident_open(self):
        incident = open_incident()
        old = timezone.now() - timedelta(hours=3)
        Dht11.objects.update(date=old)
        Incident.objects.update(debut=old)
        data = self.data()
        self.assertFalse(data["sensor_online"])
        self.assertEqual(data["latest"]["compliance"], "high")
        self.assertEqual(data["incident"]["id"], incident.pk)
        self.client.get(reverse("dashboard"))
        self.assertTrue(Incident.objects.get().en_cours)

    def test_stale_compliant_reading_is_marked_offline(self):
        enregistrer_mesure(5, 50)
        Dht11.objects.update(date=timezone.now() - timedelta(minutes=5))
        data = self.data()
        self.assertEqual((data["sensor_online"], data["latest"]["compliance"]), (False, "normal"))

    def test_only_a_compliant_measure_closes(self):
        open_incident()
        for temperature in (9, 1.9, 8.1):
            enregistrer_mesure(temperature, 50)
            self.assertTrue(Incident.objects.get().en_cours)
        enregistrer_mesure(8, 50)
        self.assertIsNone(self.data()["incident"])


class StaleTelegramTests(TestCase):
    def test_temp_does_not_call_an_old_reading_compliant(self):
        from .telegram_commands import cmd_temp
        Dht11.objects.create(temperature=5, humidity=50)
        Dht11.objects.update(date=timezone.now() - timedelta(minutes=5))
        self.assertNotIn("🟢", cmd_temp())
        self.assertIn("hors ligne", cmd_temp())
