"""发布存档与补发复核子系统。

对外主要入口：

- ``ReleaseArchiveService``（``app.services.release_archive``）：发布存档、
  待归档清单、温度更正、补发复核、受理/回执核验、独立 18 度审核与重新确认。
- ``ArchiveRouter``（``app.routers.archive``）：``/api/archive/*`` HTTP 接口。

领域约定见 ``backend/ARCHIVE_WORKFLOW.md`` 与
``backend/tests/test_release_archive.py``。
"""
