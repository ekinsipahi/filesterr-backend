from django.urls import path
from .api.views import (
    FileUploadView,
    FileListView,
    FileDetailView,
    FileSettingsView,
    FilePublicInfoView,
    FileDownloadView,
    FileDeleteByTokenView,
    ClaimFilesView,
    FolderListView,
    FolderDetailView,
    FileMoveView,
    ZipBatchDownloadView,
)

urlpatterns = [
    path('upload/',                                FileUploadView.as_view(),        name='file-upload'),
    path('',                                       FileListView.as_view(),          name='file-list'),
    path('<uuid:file_id>/',                        FileDetailView.as_view(),        name='file-detail'),
    path('<uuid:file_id>/settings/',               FileSettingsView.as_view(),      name='file-settings'),
    path('<uuid:file_id>/move/',                   FileMoveView.as_view(),          name='file-move'),
    path('public/<uuid:share_token>/',             FilePublicInfoView.as_view(),    name='file-public'),
    path('public/<uuid:share_token>/download/',    FileDownloadView.as_view(),      name='file-download'),
    path('delete/<uuid:share_token>/',             FileDeleteByTokenView.as_view(), name='file-delete-by-token'),
    path('claim/',                                 ClaimFilesView.as_view(),        name='file-claim'),
    path('folders/',                               FolderListView.as_view(),        name='folder-list'),
    path('folders/<uuid:folder_id>/',              FolderDetailView.as_view(),      name='folder-detail'),
    path('zip/',                                   ZipBatchDownloadView.as_view(),  name='file-zip-batch'),
]
