import unittest

from public_extractors import _commons_title
from source_router import resolve_source


class SourceRouterTests(unittest.TestCase):
    def test_direct_video(self):
        self.assertEqual(resolve_source("https://cdn.example/video.mp4"), "direct")

    def test_additional_direct_video_formats(self):
        for extension in (".webm", ".mov", ".mkv", ".ts", ".3gp", ".ogv"):
            with self.subTest(extension=extension):
                self.assertEqual(
                    resolve_source("https://cdn.example/video" + extension), "direct"
                )

    def test_extensionless_public_url_uses_extractor_fallback(self):
        self.assertEqual(resolve_source("https://cdn.example/watch/abc"), "extractor")

    def test_wikimedia_route(self):
        self.assertEqual(
            resolve_source("https://commons.wikimedia.org/wiki/File:Sample.webm"),
            "wikimedia",
        )

    def test_archive_route(self):
        self.assertEqual(
            resolve_source("https://archive.org/details/sample-item"),
            "archive",
        )

    def test_youtube_and_crunchyroll_are_blocked(self):
        for url in (
            "https://youtube.com/watch?v=abc",
            "https://www.youtube.com/watch?v=abc",
            "https://youtu.be/abc",
            "https://crunchyroll.com/series/example",
            "https://www.crunchyroll.ca/watch/example",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                resolve_source(url)

    def test_commons_file_title(self):
        self.assertEqual(
            _commons_title("https://commons.wikimedia.org/wiki/File:Sample_video.webm"),
            "File:Sample video.webm",
        )

    def test_commons_redirect_title(self):
        self.assertEqual(
            _commons_title(
                "https://commons.wikimedia.org/wiki/Special:Redirect/file/Sample.webm"
            ),
            "File:Sample.webm",
        )


if __name__ == "__main__":
    unittest.main()
