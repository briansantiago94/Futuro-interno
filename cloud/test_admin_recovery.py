from unittest.mock import patch, Mock
from django.test import TestCase
from django.utils import timezone
from datetime import timedelta
from flota.models import AppUser
from flota.access import session_fingerprint
from cloud.models import Provision, AdminGrant
from cloud.security import restore_santiago_admin as restore_owner


def restore_santiago_admin():
    """Propietario con contraseña propia: la inicial pública nunca abre sesión web."""
    user = restore_owner()
    if user.must_change_password:
        user.set_password('Strong-test-2847-owner')
        user.save()
    return user


class AdminRecoveryTests(TestCase):
    def test_model_cannot_demote_disable_or_rename_santiago(self):
        user = restore_santiago_admin()
        user.role, user.active, user.permissions, user.name = 'operator', False, [], 'Renombrado'
        user.save()
        user.refresh_from_db()
        self.assertEqual((user.name, user.role, user.active, user.permissions, user.web_access_enabled),
                         ('Santiago', 'admin', True, None, True))

    def test_anonymous_google_recovery_requires_verified_owner(self):
        AppUser.objects.filter(is_owner=True).update(must_change_password=True)
        response = self.client.get('/oauth/google/iniciar/', {'next': 'https://evil.invalid'})
        self.assertEqual(response.status_code,302)
        flow = self.client.session['oauth_flow']
        claims = {'nonce':flow['nonce'], 'email_verified':True, 'email':'owner@example.com',
                  'sub':'owner-sub', 'iat':timezone.now().timestamp()}
        token = Mock(); token.json.return_value={'id_token':'test-only'}
        with patch('cloud.views.requests.post',return_value=token), patch('cloud.views.verify_oauth2_token',return_value=claims):
            response=self.client.get('/api/auth/google/callback',{'state':flow['state'],'code':'test-only'})
        self.assertRedirects(response,'/usuarios/', fetch_redirect_response=False)
        # Con la contraseña inicial pública, lo primero es definir una propia.
        self.assertRedirects(self.client.get('/usuarios/'), '/mi-usuario/clave-inicial/', fetch_redirect_response=False)
        user=AppUser.objects.get(pk=self.client.session['app_user_id'])
        self.assertEqual(user.name,'Santiago')
        self.assertEqual(user.permissions,None)
        self.assertTrue(AdminGrant.objects.filter(user=user).exists())

    def test_original_user_forms_require_google_for_writes(self):
        user=restore_santiago_admin()
        session=self.client.session
        session.update({'app_user_id':user.pk,'app_auth_hash':session_fingerprint(user)});session.save()
        response=self.client.get('/usuarios/')
        self.assertTemplateUsed(response,'flota/user_list.html')
        self.assertContains(response,'Verificar con Google')
        response=self.client.get('/usuarios/nuevo/')
        self.assertTemplateUsed(response,'flota/user_form.html')
        self.assertEqual(self.client.post('/usuarios/nuevo/',{'name':'Blocked'}).status_code,403)

    def test_import_style_raw_permissions_are_repaired(self):
        AppUser.objects.filter(name='Santiago').update(role='operator', permissions=[],active=False)
        user=restore_santiago_admin()
        self.assertEqual((user.role,user.permissions,user.active),('admin',None,True))

    def test_verified_original_form_can_save_multiple_users(self):
        user=restore_santiago_admin()
        session=self.client.session
        session.update({'app_user_id':user.pk,'app_auth_hash':session_fingerprint(user)});session.save()
        grant=AdminGrant.objects.create(user=user,session_key=session.session_key,
            fingerprint=session_fingerprint(user),action='/api/admin/users',
            expires_at=timezone.now()+timedelta(hours=12),google_subject='owner-sub')
        session['admin_grant']=str(grant.pk);session.save()
        for name in ['Native One','Native Two']:
            response=self.client.post('/usuarios/nuevo/',{'name':name,'role':'operator','active':'on',
                'requires_password':'on','password':'Strong-test-2847-native','confirm_password':'Strong-test-2847-native'})
            self.assertEqual(response.status_code,302)
            self.assertTrue(AppUser.objects.filter(name=name).exists())
        self.assertTrue(AdminGrant.objects.filter(pk=grant.pk,consumed_at__isnull=True).exists())
