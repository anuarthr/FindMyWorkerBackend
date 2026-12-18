"""
Tests de las fotos del portafolio de la demo (seed_demo).

Cubre:
- Cada trabajo del portafolio demo tiene su foto en users/demo_photos, en JPEG
  RGB de 800x600, y figura en CREDITS.md
- seed_demo usa esa foto y, si falta, dibuja un relleno
- El relleno sale en JPEG RGB de 800x600, como antes
- El relleno conserva el color del trabajador: el degradado era negro opaco
  (ImageDraw ignora el alfa en una imagen RGB) y la foto salía entera negra
- La banda del título es más oscura que el fondo y lleva texto claro

No usa la base de datos: solo lee y genera imágenes en memoria.
"""
from io import BytesIO

from django.test import SimpleTestCase
from PIL import Image, ImageStat

from users.management.commands.seed_demo import (
    DEMO_PHOTOS_DIR,
    WORKERS,
    _make_placeholder_image,
    _portfolio_photo,
)

WIDTH, HEIGHT = 800, 600


def _render(label, color):
    content = _make_placeholder_image(label, color)
    image = Image.open(BytesIO(content.read()))
    image.load()
    return image


def _mean(image, box):
    return ImageStat.Stat(image.crop(box)).mean


def _portfolio_entries():
    for worker in WORKERS:
        for entry in worker['portfolio']:
            yield worker, entry


class DemoPhotoTests(SimpleTestCase):
    def test_every_portfolio_entry_has_an_800x600_jpeg_photo(self):
        for _worker, entry in _portfolio_entries():
            with self.subTest(item=entry['title']):
                path = DEMO_PHOTOS_DIR / entry['photo']
                self.assertTrue(path.is_file(), f'missing {path}')
                with Image.open(path) as image:
                    self.assertEqual(image.format, 'JPEG')
                    self.assertEqual(image.mode, 'RGB')
                    self.assertEqual(image.size, (WIDTH, HEIGHT))

    def test_every_photo_is_credited(self):
        credits = (DEMO_PHOTOS_DIR / 'CREDITS.md').read_text(encoding='utf-8')
        for _worker, entry in _portfolio_entries():
            with self.subTest(photo=entry['photo']):
                self.assertIn(f"`{entry['photo']}`", credits)

    def test_portfolio_photo_returns_the_bundled_file(self):
        worker, entry = next(_portfolio_entries())

        content = _portfolio_photo(entry, worker['color'])

        self.assertEqual(content.read(), (DEMO_PHOTOS_DIR / entry['photo']).read_bytes())

    def test_portfolio_photo_falls_back_to_a_placeholder(self):
        color = (39, 174, 96)
        for entry in (
            {'title': 'Sin foto'},
            {'title': 'Foto que no existe', 'photo': 'no_existe.jpg'},
        ):
            with self.subTest(entry=entry):
                content = _portfolio_photo(entry, color)
                image = Image.open(BytesIO(content.read()))

                self.assertEqual(image.size, (WIDTH, HEIGHT))
                mean = _mean(image, (0, 0, WIDTH, HEIGHT // 2))
                self.assertLessEqual(abs(mean[1] - color[1]), 30)


class PlaceholderImageTests(SimpleTestCase):
    def test_is_an_800x600_rgb_jpeg(self):
        image = _render('Fachada residencial', (39, 174, 96))

        self.assertEqual(image.format, 'JPEG')
        self.assertEqual(image.mode, 'RGB')
        self.assertEqual(image.size, (WIDTH, HEIGHT))

    def test_top_half_keeps_the_worker_colour(self):
        for worker in WORKERS:
            color = worker['color']
            with self.subTest(worker=worker['first_name'], color=color):
                image = _render(worker['portfolio'][0]['title'], color)

                mean = _mean(image, (0, 0, WIDTH, HEIGHT // 2))

                # A gentle gradient may darken it a little, never to black.
                for channel, (got, wanted) in enumerate(zip(mean, color)):
                    self.assertLessEqual(
                        abs(got - wanted), 30,
                        f'channel {channel}: mean {got:.0f}, requested {wanted}',
                    )

    def test_label_band_is_darker_than_the_photo_and_has_light_text(self):
        color = (231, 76, 60)
        image = _render('Instalación de panel solar doméstico', color)
        band = image.crop((40, HEIGHT - 110, WIDTH - 40, HEIGHT - 30)).convert('L')
        above = image.crop((40, HEIGHT - 200, WIDTH - 40, HEIGHT - 120)).convert('L')

        self.assertLess(ImageStat.Stat(band).mean[0], ImageStat.Stat(above).mean[0])
        # Some pixels of the title are close to white.
        self.assertGreaterEqual(band.getextrema()[1], 220)
