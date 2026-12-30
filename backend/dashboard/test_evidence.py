"""Exercise private uploads through the normal HTTP entry points."""
import hashlib
from io import BytesIO
import json
import secrets
from unittest.mock import patch
from uuid import uuid4

from config.view_tests import demo_workspace, isolated_views
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from PIL import Image

from .models import AgentMessage, Evidence, EvidenceUsage


@demo_workspace
@isolated_views
class EvidenceTests(TestCase):
    story = '/api/v1/projects/ui/stories/US-124/evidence/'
    private = '/private/projects/ui/stories/US-124/evidence/'

    def setUp(self):
        self.writer, self.reader = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.grants = [
            {'actor': actor, 'sha256': hashlib.sha256(token.encode()).hexdigest(),
             'projects': ['ui'], 'scopes': scopes}
            for actor, token, scopes in [
                ('writer', self.writer, ['evidence:write']),
                ('reader', self.reader, ['evidence:read', 'messages:read']),
            ]
        ]
        env = patch.dict('os.environ', {'DCH_AGENT_GRANTS': json.dumps(self.grants)})
        env.start()
        self.addCleanup(env.stop)
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST='localhost')
        self.key = str(uuid4())

    def upload(self, path=None, token=None, **changes):
        image = BytesIO()
        metadata = Image.Exif()
        metadata[315] = 'Discard this author metadata'
        Image.new('RGB', (20, 12), 'white').save(image, 'PNG', exif=metadata)
        body = {'evidence_id': self.key, 'caption': 'Example mobile check',
                'image': SimpleUploadedFile('screen.png', image.getvalue(), 'image/png')}
        return self.client.post(path or self.story, {**body, **changes},
                                HTTP_AUTHORIZATION='Bearer ' + (token or self.writer))

    def read(self, path, token=None):
        return self.client.get(path, HTTP_AUTHORIZATION='Bearer ' + (token or self.reader))

    def test_story_upload_normalizes_and_retries(self):
        self.assertEqual(self.upload().status_code, 201)
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.upload(caption='Changed').status_code, 409)
        self.assertEqual(Evidence.objects.count(), 1)
        listing = self.read(self.story).json()['evidence']
        self.assertEqual(listing[0]['story'], 'US-124')
        response = self.read(listing[0]['url'])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/jpeg')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertIn('no-store', response['Cache-Control'])
        with Image.open(BytesIO(response.content)) as image:
            self.assertEqual(image.size, (20, 12))
            self.assertFalse(image.getexif())

    def test_reply_evidence_is_visible_in_message_and_story_reads(self):
        reply = AgentMessage.objects.create(project='ui', thread='THR-001', actor='writer',
                                            message_id=uuid4(), text='Screenshots attached.')
        path = f'/api/v1/projects/ui/threads/THR-001/messages/{reply.pk}/evidence/'
        self.assertEqual(self.upload(path).status_code, 201)
        self.assertEqual(self.upload(path, evidence_id=str(uuid4())).status_code, 201)
        self.assertEqual(len(self.read(self.story).json()['evidence']), 2)
        listing = self.read('/api/v1/projects/ui/threads/THR-001/messages/').json()['messages']
        self.assertNotIn('evidence', listing[0])
        attachments = self.read(listing[0]['evidence_url']).json()['evidence']
        self.assertEqual(len(attachments), 2)
        self.assertEqual(self.read(attachments[0]['url']).status_code, 200)
        reply.actor = 'someone_else'
        reply.save()
        self.assertEqual(self.upload(path, evidence_id=str(uuid4())).status_code, 403)
        self.assertEqual(self.upload(path.replace('THR-001', 'THR-002')).status_code, 404)

    def test_scope_project_authentication_and_public_isolation(self):
        self.assertEqual(self.upload(token=self.reader).status_code, 403)
        self.assertEqual(self.read(self.story, self.writer).status_code, 403)
        self.assertEqual(self.upload(self.story.replace('ui/', 'docs/')).status_code, 403)
        self.assertEqual(self.upload(self.story.replace('US-124', 'US-121')).status_code, 404)
        self.assertEqual(self.client.get(self.story).status_code, 401)
        with patch.dict('os.environ', {'DCH_AGENT_GRANTS': ''}):
            self.assertEqual(self.upload().status_code, 404)
        self.assertEqual(self.upload(caption='Private screenshot marker').status_code, 201)
        path = self.read(self.story).json()['evidence'][0]['url']
        self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.read(path.replace('ui/', 'docs/')).status_code, 403)
        for public in ('/', '/stories/?project=ui', '/conversations/'):
            self.assertNotContains(self.client.get(public), 'Private screenshot marker')
        self.assertEqual(self.client.get(self.private).status_code, 302)

    def test_invalid_images_and_relationships(self):
        for changes in (
            {'image': SimpleUploadedFile('fake.png', b'<svg/>', 'image/png')},
            {'caption': ' '}, {'caption': 'x'*241}, {'evidence_id': 'bad'},
            {'image': SimpleUploadedFile('large.jpg', b'x'*(4*1024*1024+1), 'image/jpeg')},
        ):
            self.assertIn(self.upload(**changes).status_code, (400, 413))
        self.assertFalse(Evidence.objects.exists())
        self.assertEqual(self.upload(self.story.replace('US-124', 'unknown')).status_code, 404)
        with patch('dashboard.evidence.MAX_PIXELS', 1):
            self.assertEqual(self.upload().status_code, 400)

    def test_staff_gallery_permissions_csrf_and_private_images(self):
        staff = get_user_model().objects.create_user('staff', is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.private).status_code, 403)
        staff.is_superuser = True
        staff.save()
        page = self.client.get(self.private)
        self.assertContains(page, 'Story evidence')
        self.assertContains(page, 'href="/static/dashboard/css/app.css?v=')
        self.assertContains(page, 'src="/static/dashboard/js/evidence.js?v=')
        self.assertEqual(self.client.post(self.private, {}).status_code, 403)
        self.assertEqual(self.upload(caption='<script>marker</script>').status_code, 201)
        self.assertContains(self.client.get(self.private), '&lt;script&gt;marker&lt;/script&gt;')
        key = Evidence.objects.get().pk
        path = f'/private/projects/ui/evidence/{key}/'
        self.assertEqual(self.client.get(path).status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(path).status_code, 302)
        self.assertEqual(self.client.get(self.story).status_code, 401)

    def test_staff_can_upload_with_csrf_and_view_story_link(self):
        user = get_user_model().objects.create_superuser('owner', password=None)
        self.client.force_login(user)
        self.client.get(self.private)
        csrf = self.client.cookies['csrftoken'].value
        response = self.upload(self.private, csrfmiddlewaretoken=csrf)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Evidence.objects.get().actor, 'staff-' + str(user.pk))
        self.assertContains(self.client.get('/stories/?project=ui&story=US-124'), self.private)

    def test_storage_limits_preserve_retries_and_release_deleted_evidence(self):
        with patch('dashboard.evidence.MAX_PROJECT_IMAGES', 1):
            self.assertEqual(self.upload().status_code, 201)
            self.assertEqual(self.upload().status_code, 200)
            self.assertEqual(EvidenceUsage.objects.get().count, 1)
            self.assertEqual(self.upload(evidence_id=str(uuid4())).status_code, 413)
            Evidence.objects.get().delete()
            usage = EvidenceUsage.objects.get()
            self.assertEqual((usage.count, usage.total_bytes), (0, 0))
            self.assertEqual(self.upload().status_code, 201)
        with patch('dashboard.evidence.MAX_PROJECT_BYTES', 1):
            self.assertEqual(self.upload(evidence_id=str(uuid4())).status_code, 413)
        self.assertEqual(Evidence.objects.count(), 1)
