"""
Cloudflare R2 Storage Backend.

R2, Amazon S3 API ile tam uyumludur.
Tek fark: endpoint URL ve ACL yok.

Kullanım (prod settings'te):
    DEFAULT_FILE_STORAGE = 'apps.core.storage.r2.R2Storage'

Bu dosyayı ayrıca import ederek private/public bucket ayrımı yapabilirsin:
    from apps.core.storage.r2 import R2PublicStorage, R2PrivateStorage
"""
from storages.backends.s3boto3 import S3Boto3Storage
from django.conf import settings


class R2Storage(S3Boto3Storage):
    """
    Ana R2 storage — pre-signed URL ile private erişim.
    Dosya indirme linkleri 1 saat geçerli.
    """
    # R2 ACL desteklemez
    default_acl          = None
    file_overwrite       = False
    querystring_auth     = True          # pre-signed URL
    querystring_expire   = 3600          # 1 saat
    signature_version    = 's3v4'
    addressing_style     = 'path'        # R2 path-style gerektirir

    @property
    def endpoint_url(self):
        return settings.AWS_S3_ENDPOINT_URL

    def generate_presigned_download_url(self, storage_key: str, filename: str, expires: int = 60) -> str:
        """
        Kısa süreli (default 60sn) indirme URL'i üretir.
        Her çağrıda farklı imzalı URL döner — paylaşılamaz, bucket direkt erişilemiyor.
        """
        safe_name = filename.encode('ascii', 'replace').decode('ascii')
        # self.connection is a boto3 resource; pre-signed URLs need the underlying client
        client = self.connection.meta.client
        return client.generate_presigned_url(
            'get_object',
            Params={
                'Bucket':                      self.bucket_name,
                'Key':                         storage_key,
                'ResponseContentDisposition':  f'attachment; filename="{safe_name}"',
            },
            ExpiresIn=expires,
        )


class R2PublicStorage(R2Storage):
    """
    Public dosyalar için (varsa R2 custom domain ile CDN önünde).
    Download sayfasında direkt link vermek istersen.
    """
    querystring_auth = False

    @property
    def base_url(self):
        custom = getattr(settings, 'R2_CUSTOM_DOMAIN', None)
        if custom:
            return f'https://{custom}/'
        return super().base_url
