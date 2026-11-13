from datetime import timedelta

from django.contrib.sessions.middleware import SessionMiddleware
from django.test import RequestFactory, TestCase
from django.utils import timezone

from flota.access import logout_app_user
from flota.models import AppUser
from .models import AdminGrant, LoginBucket
from .security import allow_login


class SecurityCleanupTests(TestCase):
    def test_login_removes_old_buckets_without_resetting_current_limits(self):
        now = timezone.now()
        LoginBucket.objects.create(key='old', started_at=now - timedelta(hours=25))
        LoginBucket.objects.create(key='recent', started_at=now - timedelta(hours=23))
        for _ in range(10):
            self.assertTrue(allow_login('Prueba', '127.0.0.1'))
        self.assertFalse(allow_login('Prueba', '127.0.0.1'))
        self.assertFalse(LoginBucket.objects.filter(key='old').exists())
        self.assertTrue(LoginBucket.objects.filter(key='recent').exists())

    def test_logout_revokes_only_current_session_and_keeps_consumed_timestamp(self):
        request = RequestFactory().get('/')
        SessionMiddleware(lambda r: None).process_request(request)
        request.session['test'] = True
        request.session.save()
        user = AppUser.objects.get(name='Santiago')
        fields = dict(user=user, fingerprint='fingerprint', action='/api/admin/users',
                      google_subject='test-subject', expires_at=timezone.now() + timedelta(hours=1))
        current = AdminGrant.objects.create(session_key=request.session.session_key, **fields)
        other = AdminGrant.objects.create(session_key='other-session', **fields)
        previous = timezone.now() - timedelta(minutes=5)
        consumed = AdminGrant.objects.create(session_key=request.session.session_key, consumed_at=previous, **fields)
        logout_app_user(request)
        current.refresh_from_db(); other.refresh_from_db(); consumed.refresh_from_db()
        self.assertIsNotNone(current.consumed_at)
        self.assertIsNone(other.consumed_at)
        self.assertEqual(consumed.consumed_at, previous)
        self.assertIsNone(request.session.session_key)
