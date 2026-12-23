from django.test import Client

from accounts.models import User
from accounts.roles import Role
from config.testing import PASSWORD, ApiTest, in_days


class AccessPolicyTests(ApiTest):
    def test_each_role_gets_exactly_what_the_policy_allows(self):
        batch = self.stock("B1", 100, 90)
        medicine = {
            "code": "NEW-1", "name": "New", "form": "tablet",
            "unit": "tablet", "category": self.category.pk,
        }
        receive = {"batch_number": "B2", "expiry_date": in_days(30).isoformat(), "quantity": 5}
        A, M, P, U = Role.ADMIN, Role.MANAGER, Role.PHARMACIST, Role.AUDITOR
        cases = [
            ("get", "/api/medicines/", None, {A, M, P, U}),
            ("get", "/api/movements/", None, {A, M, P, U}),
            ("get", "/api/summary/", None, {A, M, P, U}),
            ("post", "/api/medicines/", medicine, {A, M}),
            ("patch", self.url(), {"location": "Z9"}, {A, M}),
            ("post", "/api/categories/", {"name": "Skin"}, {A, M}),
            ("post", self.url("receive"), receive, {A, M}),
            ("post", self.url("issue"), {"quantity": 1}, {A, P}),
            ("post", self.url("adjust"), {"batch": batch.pk, "counted": 3, "note": "Count"}, {A, M}),
            ("post", self.url("restore"), {}, {A, M}),
            ("delete", self.url(), None, {A, M}),
            ("get", "/api/users/", None, {A}),
            ("post", "/api/users/", {}, {A}),
        ]
        for method, url, body, allowed in cases:
            for role in Role:
                with self.subTest(method=method, url=url, role=role):
                    response = getattr(self.as_role(role), method)(url, body)
                    self.assertEqual(response.status_code != 403, role in allowed)

    def test_anonymous_requests_are_refused(self):
        for url in ("/api/medicines/", "/api/audit/", "/api/users/", "/api/auth/me/"):
            self.assertIn(self.client.get(url).status_code, (401, 403), url)

    def test_refused_requests_are_audited(self):
        self.as_role(Role.AUDITOR).post(self.url("issue"), {"quantity": 1})
        event = self.audited("access.denied")[0]
        self.assertEqual(event["actor"]["username"], "auditor")
        self.assertIn(self.url("issue"), event["summary"])


class SignInTests(ApiTest):
    def test_session_sign_in_and_out(self):
        body = {"username": "manager", "password": PASSWORD}
        self.assertEqual(self.client.post("/api/auth/login/", body).data["role"], "manager")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)
        self.assertEqual(self.client.post("/api/auth/logout/").status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 403)

    def test_login_needs_a_csrf_token(self):
        response = Client(enforce_csrf_checks=True).post(
            "/api/auth/login/", {"username": "manager", "password": PASSWORD}, "application/json"
        )
        self.assertEqual(response.status_code, 403)

    def test_failed_sign_in_is_audited_without_the_password(self):
        response = self.client.post("/api/auth/login/", {"username": "manager", "password": "guess"})
        self.assertEqual(response.status_code, 400)
        event = self.audited("auth.login_failed")[0]
        self.assertNotIn("guess", str(event))

    def test_repeated_attempts_are_throttled(self):
        body = {"username": "manager", "password": "guess"}
        codes = [self.client.post("/api/auth/login/", body).status_code for _ in range(11)]
        self.assertEqual(codes[-1], 429)

    def test_token_works_until_the_account_is_deactivated(self):
        body = {"username": "pharmacist", "password": PASSWORD}
        token = self.client.post("/api/auth/token/", body).data["token"]
        headers = {"HTTP_AUTHORIZATION": f"Token {token}"}
        self.assertEqual(self.client.get("/api/medicines/", **headers).status_code, 200)
        user = self.users[Role.PHARMACIST]
        self.as_role(Role.ADMIN).patch(f"/api/users/{user.pk}/", {"is_active": False})
        self.client.force_authenticate(None)
        self.assertIn(self.client.get("/api/medicines/", **headers).status_code, (401, 403))

    def test_changing_password(self):
        self.client.force_login(self.users[Role.AUDITOR])
        wrong = {"current_password": "no", "password": "Another-one-88"}
        self.assertEqual(self.client.post("/api/auth/password/", wrong).status_code, 400)
        weak = {"current_password": PASSWORD, "password": "12345"}
        self.assertEqual(self.client.post("/api/auth/password/", weak).status_code, 400)
        good = {"current_password": PASSWORD, "password": "Another-one-88"}
        self.assertEqual(self.client.post("/api/auth/password/", good).status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)


class UserManagementTests(ApiTest):
    def test_create_user_hashes_the_password_and_never_returns_it(self):
        body = {"username": "nila", "role": "pharmacist", "password": PASSWORD}
        response = self.as_role(Role.ADMIN).post("/api/users/", body)
        self.assertEqual(response.status_code, 201)
        self.assertNotIn("password", response.data)
        self.assertTrue(User.objects.get(username="nila").check_password(PASSWORD))
        self.assertNotIn(PASSWORD, str(self.audited("user.created")))

    def test_password_is_required_and_checked(self):
        client = self.as_role(Role.ADMIN)
        for extra in ({}, {"password": "123"}):
            response = client.post("/api/users/", {"username": "nila", "role": "auditor", **extra})
            self.assertEqual(response.status_code, 400)

    def test_last_administrator_cannot_be_removed(self):
        admin = self.users[Role.ADMIN]
        client = self.as_role(Role.ADMIN)
        for change in ({"role": "auditor"}, {"is_active": False}):
            self.assertEqual(client.patch(f"/api/users/{admin.pk}/", change).status_code, 409)
        admin.refresh_from_db()
        self.assertEqual((admin.role, admin.is_active), ("admin", True))

    def test_role_change_is_audited_with_both_values(self):
        user = self.users[Role.AUDITOR]
        self.as_role(Role.ADMIN).patch(f"/api/users/{user.pk}/", {"role": "manager"})
        changes = self.audited("user.updated")[0]["changes"]
        self.assertEqual(changes, {"role": {"from": "auditor", "to": "manager"}})
