"""
Tests de las fotos de relleno del portafolio de la demo (seed_demo).

Cubre:
- La foto sale en JPEG RGB de 800x600, como antes
- La foto conserva el color del trabajador: el degradado era negro opaco
  (ImageDraw ignora el alfa en una imagen RGB) y la foto salía entera negra
- La banda del título es más oscura que el fondo y lleva texto claro

No usa la base de datos: solo genera la imagen en memoria.
"""
from io import BytesIO

from django.test import SimpleTestCase
from PIL import Image, ImageStat

from users.management.commands.seed_demo import WORKERS, _make_placeholder_image

WIDTH, HEIGHT = 800, 600


def _render(label, color):
    content = _make_placeholder_image(label, color)
    image = Image.open(BytesIO(content.read()))
    image.load()
    return image


def _mean(image, box):
    return ImageStat.Stat(image.crop(box)).mean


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
