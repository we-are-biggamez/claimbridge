"""
Uploaded-file storage for hosts without a writable disk (e.g. Vercel).

Files are saved in a PRIVATE S3-compatible bucket (Supabase Storage). Their web
addresses stay /media/<path>, exactly like local files, so every page goes through
ClaimBridge: logos and product photos via core.views.public_media, claim
attachments via the permission-checked claim view. Nothing in the bucket is
ever linked to directly.
"""

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from storages.backends.s3 import S3Storage


class PrivateMediaStorage(S3Storage):
    def url(self, name, *args, **kwargs):
        # Same address format as local files: /media/logos/abc.png
        return FileSystemStorage(base_url=settings.MEDIA_URL).url(name)
