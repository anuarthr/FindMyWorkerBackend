"""
Fotos de perfil, del portafolio y de las reseñas (users/photos.py).

Las tres se guardan derechas, reducidas, solo con la imagen y con un nombre al azar, y lo
que no es una foto contesta 400. Aquí se dibujan con datos de teléfono inventados y se
guardan en memoria o en una carpeta temporal. El comando que limpia las ya guardadas se
prueba también contra un bucket simulado: ninguna petición sale a la red.
"""
import io
import os
import struct
import tempfile
import urllib.parse
from datetime import datetime, timezone
from unittest.mock import patch

from botocore.awsrequest import AWSResponse
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import models
from django.test import SimpleTestCase
from PIL import ExifTags, Image, ImageCms, PngImagePlugin
from rest_framework.test import APITestCase

from orders.models import Review, ServiceOrder
from users import photos
from users.constants import MAX_IMAGE_SIZE_BYTES, MAX_IMAGE_WIDTH
from users.management.commands import boot_tasks
from users.management.commands.clean_stored_photos import stored_files
from users.models import PortfolioItem
from users.photos import PhotoField, clean_photo
from users.tests.test_media_storage import SUPABASE_ENV, load_settings

User = get_user_model()

FIELDS = ('avatar', 'portfolio', 'review')
EXTENSIONS = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}
NOT_A_PHOTO = 'El archivo no es una foto JPG, PNG o WEBP, o está dañado.'

STATIC = {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}
IN_MEMORY = {'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'}, 'staticfiles': STATIC}

PHONE = 'TELEFONO-INVENTADO'
XMP = (
    '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:Description '
    f'tiff:Make="{PHONE}" exif:GPSLatitude="11,14.4N"/></x:xmpmeta>'
)

# Cómo deja el teléfono los píxeles de una foto derecha según la orientación que apunta.
AS_THE_PHONE_STORES_IT = {
    1: None,
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_90,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_270,
}


def drawing(size=(40, 80)):
    """Una foto vertical con tres esquinas distintas, para ver si está derecha"""
    width, height = size
    corner = width // 4
    image = Image.new('RGB', size, 'white')
    image.paste('red', (0, 0, corner, corner))
    image.paste('lime', (width - corner, 0, width, corner))
    image.paste('blue', (0, height - corner, corner, height))
    return image


def encode(image, photo_format, **options):
    if photo_format == 'JPEG':
        options = {'quality': 95, 'subsampling': 0, **options}
    content = io.BytesIO()
    image.save(content, photo_format, **options)
    return content.getvalue()


def phone_photo(photo_format, orientation=1, size=(40, 80), exif=True, xmp=True):
    """El dibujo como lo guardaría un teléfono: con su marca y su posición en el EXIF y en el XMP"""
    turn = AS_THE_PHONE_STORES_IT[orientation]
    image = drawing(size) if turn is None else drawing(size).transpose(turn)
    options = {}
    if exif:
        options['exif'] = Image.Exif()
        options['exif'][ExifTags.Base.Make] = PHONE
        options['exif'][ExifTags.Base.Orientation] = orientation
        options['exif'][ExifTags.IFD.GPSInfo] = {
            ExifTags.GPS.GPSLatitudeRef: 'N', ExifTags.GPS.GPSLatitude: (11.0, 14.0, 24.0),
            ExifTags.GPS.GPSLongitudeRef: 'W', ExifTags.GPS.GPSLongitude: (74.0, 12.0, 18.0),
        }
    if xmp and photo_format == 'PNG':
        options['pnginfo'] = PngImagePlugin.PngInfo()
        options['pnginfo'].add_itxt('XML:com.adobe.xmp', XMP)
        options['pnginfo'].add_text('Source', PHONE)
    elif xmp:
        options['xmp'] = XMP.encode()
    if xmp and photo_format == 'JPEG':
        options['comment'] = PHONE.encode()
    return encode(image, photo_format, **options)


def opened(content):
    image = Image.open(io.BytesIO(content))
    image.load()
    return image


def cleaned(content):
    return clean_photo(ContentFile(content)).read()


class PhotoAssertions:

    def assertUpright(self, content, size=(40, 80)):
        image = opened(content).convert('RGB')
        self.assertEqual(image.size, size)
        right, bottom = size[0] - 4, size[1] - 4
        for point, color in {
            (3, 3): (255, 0, 0), (right, 3): (0, 255, 0), (3, bottom): (0, 0, 255), (right, bottom): (255, 255, 255),
        }.items():
            for channel, expected in zip(image.getpixel(point), color):
                self.assertAlmostEqual(channel, expected, delta=60, msg=f'la esquina {point}')

    def assertOnlyTheImage(self, content):
        self.assertNotIn(PHONE.encode(), content)
        self.assertNotIn(b'GPSLatitude', content)
        self.assertEqual(dict(opened(content).getexif()), {})
        self.assertNotIn('xmp', opened(content).info)


class PhotoUploadTests(PhotoAssertions, APITestCase):
    """Los tres campos, por la API"""

    def setUp(self):
        self.enterContext(self.settings(STORAGES=IN_MEMORY))  # uno vacío para cada prueba
        cache.clear()  # los límites de peticiones de otras pruebas
        self.addCleanup(cache.clear)
        self.worker = User.objects.create_user(email='trabajador@test.com', password=None, role='WORKER')
        self.customer = User.objects.create_user(email='cliente@test.com', password=None, role='CLIENT')

    def upload(self, field, name, content):
        photo = SimpleUploadedFile(name, content, 'image/jpeg')
        if field == 'avatar':
            self.client.force_authenticate(self.customer)
            return self.client.patch('/api/users/me/', {'avatar': photo}, format='multipart')
        if field == 'portfolio':
            self.client.force_authenticate(self.worker)
            return self.client.post(
                '/api/users/workers/portfolio/', {'title': 'Cocina', 'image': photo}, format='multipart'
            )
        cache.clear()  # se admiten 10 reseñas por hora
        order = ServiceOrder.objects.create(
            client=self.customer, worker=self.worker.worker_profile, description='Fuga', status='COMPLETED'
        )
        self.client.force_authenticate(self.customer)
        return self.client.post(
            f'/api/orders/{order.pk}/review/',
            {'rating': 5, 'comment': 'Quedó muy bien el trabajo', 'image': photo},
            format='multipart',
        )

    def stored(self, field):
        """Nombre y contenido de la última foto guardada en ese campo"""
        photo = {
            'avatar': lambda: User.objects.get(pk=self.customer.pk).avatar,
            'portfolio': lambda: PortfolioItem.objects.latest('pk').image,
            'review': lambda: Review.objects.latest('pk').image,
        }[field]()
        with default_storage.open(photo.name) as file:
            return photo.name, file.read()

    def assertStored(self, response, field):
        self.assertIn(response.status_code, (200, 201), response.content)
        return self.stored(field)

    def assertRejected(self, response, field, messages=None):
        self.assertEqual(response.status_code, 400, response.content)
        error = response.json()['avatar' if field == 'avatar' else 'image']
        if messages:
            self.assertEqual(error, messages)

    def test_only_the_image_is_stored_and_upright(self):
        for photo_format, extension in EXTENSIONS.items():
            photo = phone_photo(photo_format, orientation=6)
            self.assertIn(PHONE.encode(), photo)
            self.assertEqual(opened(photo).size, (80, 40))  # tumbada, como la guarda un teléfono
            for field in FIELDS:
                with self.subTest(format=photo_format, field=field):
                    response = self.upload(field, f'foto.{extension}', photo)
                    name, content = self.assertStored(response, field)

                    self.assertOnlyTheImage(content)
                    self.assertUpright(content)
                    self.assertEqual(opened(content).format, photo_format)
                    self.assertTrue(name.endswith(f'.{extension}'), name)

    def test_a_photo_without_phone_data(self):
        for photo_format, extension in EXTENSIONS.items():
            for field in FIELDS:
                with self.subTest(format=photo_format, field=field):
                    response = self.upload(field, f'foto.{extension}', encode(drawing(), photo_format))
                    _name, content = self.assertStored(response, field)

                    self.assertUpright(content)
                    self.assertEqual(opened(content).format, photo_format)

    def test_transparency_is_kept(self):
        image = drawing().convert('RGBA')
        image.paste((0, 0, 0, 0), (15, 30, 25, 50))
        for photo_format in ('PNG', 'WEBP'):
            for field in FIELDS:
                with self.subTest(format=photo_format, field=field):
                    response = self.upload(field, f'foto.{EXTENSIONS[photo_format]}', encode(image, photo_format))
                    _name, content = self.assertStored(response, field)

                    alpha = opened(content).getchannel('A')
                    self.assertEqual(alpha.getpixel((20, 40)), 0)
                    self.assertEqual(alpha.getpixel((3, 3)), 255)

    def test_a_wide_photo_is_reduced(self):
        photo = encode(drawing((2000, 1000)), 'JPEG')
        for field in FIELDS:
            with self.subTest(field=field):
                _name, content = self.assertStored(self.upload(field, 'foto.jpg', photo), field)

                self.assertUpright(content, (MAX_IMAGE_WIDTH, MAX_IMAGE_WIDTH // 2))

    def test_what_is_not_a_photo_answers_400(self):
        photo = phone_photo('JPEG')
        cases = {
            'texto': b'esto no es una foto',
            'foto cortada': photo[:len(photo) * 3 // 4],
            'GIF con nombre de JPG': encode(drawing(), 'GIF'),
            'BMP con nombre de JPG': encode(drawing(), 'BMP'),
        }
        for case, content in cases.items():
            for field in FIELDS:
                with self.subTest(case=case, field=field):
                    self.assertRejected(self.upload(field, 'foto.jpg', content), field)
        self.assertEqual(list(stored_files()), [])

    def test_the_answer_says_what_is_wrong(self):
        photo = phone_photo('JPEG')
        for field in FIELDS:
            with self.subTest(field=field):
                self.assertRejected(self.upload(field, 'foto.jpg', photo[:len(photo) * 3 // 4]), field, [NOT_A_PHOTO])
                self.assertRejected(
                    self.upload(field, 'foto.jpg', photo + bytes(MAX_IMAGE_SIZE_BYTES)), field,
                    ['La imagen supera el límite de 5 MB.'],
                )
        self.assertEqual(list(stored_files()), [])

    def test_each_photo_gets_a_random_name(self):
        folders = {
            'avatar': 'avatars', 'review': 'reviews',
            'portfolio': f'portfolio/worker_{self.worker.worker_profile.pk}',
        }
        for photo_format, extension in EXTENSIONS.items():
            for field, folder in folders.items():
                with self.subTest(format=photo_format, field=field):
                    photo = f'Cocina de Marta.{extension}', phone_photo(photo_format)
                    first, _content = self.assertStored(self.upload(field, *photo), field)
                    second, _content = self.assertStored(self.upload(field, *photo), field)

                    self.assertNotEqual(first, second)
                    for name in (first, second):
                        self.assertRegex(name, rf'^{folder}/[0-9a-f]{{32}}\.{extension}$')

    def test_the_extension_matches_the_content(self):
        for field in FIELDS:
            with self.subTest(field=field):
                name, content = self.assertStored(self.upload(field, 'foto.jpg', encode(drawing(), 'PNG')), field)

                self.assertTrue(name.endswith('.png'), name)
                self.assertEqual(opened(content).format, 'PNG')

    def test_a_photo_is_processed_and_stored_once(self):
        for field in FIELDS:
            with self.subTest(field=field), patch('users.photos._rewrite', wraps=photos._rewrite) as rewrite:
                before = set(stored_files())
                self.assertStored(self.upload(field, 'foto.jpg', phone_photo('JPEG')), field)

                self.assertEqual(rewrite.call_count, 1)
                self.assertEqual(len(set(stored_files()) - before), 1)

    def test_editing_the_title_leaves_the_photo_alone(self):
        self.assertStored(self.upload('portfolio', 'foto.jpg', phone_photo('JPEG')), 'portfolio')
        photo, files = self.stored('portfolio'), list(stored_files())
        url = f"/api/users/workers/portfolio/{PortfolioItem.objects.latest('pk').pk}/"

        for title in ('Cocina nueva', 'Cocina y sala', 'Cocina terminada', 'Cocina de Marta', 'Cocina'):
            with self.subTest(title=title):
                response = self.client.patch(url, {'title': title}, format='json')

                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(self.stored('portfolio'), photo)
                self.assertEqual(list(stored_files()), files)

    def test_a_stored_photo_is_not_read_when_the_row_is_validated(self):
        self.assertStored(self.upload('review', 'foto.jpg', phone_photo('JPEG')), 'review')
        review = Review.objects.latest('pk')
        default_storage.delete(review.image.name)

        review.rating = 4
        review.save()  # valida todos los campos

        self.assertEqual(Review.objects.get(pk=review.pk).rating, 4)

    def test_a_photo_saved_from_code_is_stored_once(self):
        """Como la guarda seed_demo, sin pasar por la API"""
        item = PortfolioItem.objects.create(worker=self.worker.worker_profile, title='Cocina')

        item.image.save('demo.jpg', ContentFile(phone_photo('JPEG', orientation=8)), save=True)

        self.assertEqual(list(stored_files()), [item.image.name])
        name, content = self.stored('portfolio')
        self.assertEqual(name, item.image.name)
        self.assertOnlyTheImage(content)
        self.assertUpright(content)

    def test_the_model_rejects_a_broken_photo_too(self):
        """Lo que ve el formulario del admin"""
        photo = SimpleUploadedFile('foto.jpg', phone_photo('JPEG')[:600], 'image/jpeg')
        item = PortfolioItem(worker=self.worker.worker_profile, title='Cocina', image=photo)

        with self.assertRaises(ValidationError) as raised:
            item.full_clean()

        self.assertEqual(raised.exception.message_dict, {'image': [NOT_A_PHOTO]})


class CleanPhotoTests(PhotoAssertions, SimpleTestCase):
    """clean_photo() con fotos menos comunes"""

    def test_the_eight_orientations(self):
        for photo_format in EXTENSIONS:
            for orientation in AS_THE_PHONE_STORES_IT:
                with self.subTest(format=photo_format, orientation=orientation):
                    self.assertUpright(cleaned(phone_photo(photo_format, orientation)))

    def test_orientation_and_location_only_in_the_xmp(self):
        xmp = XMP.replace('exif:', 'tiff:Orientation="6" exif:')
        lying = drawing().transpose(Image.Transpose.ROTATE_90)
        in_png = PngImagePlugin.PngInfo()
        in_png.add_itxt('XML:com.adobe.xmp', xmp)
        for photo_format in EXTENSIONS:
            with self.subTest(format=photo_format):
                options = {'pnginfo': in_png} if photo_format == 'PNG' else {'xmp': xmp.encode()}
                content = cleaned(encode(lying, photo_format, **options))

                self.assertUpright(content)
                self.assertOnlyTheImage(content)

    def test_broken_tags_do_not_reject_the_photo(self):
        for photo_format in EXTENSIONS:
            for exif in (b'Exif\0\0basura', b'Exif\0\0II*', b'Exif\0\0II*\0\x08\0\0\0\x05\0\x12\x01\x03\0'):
                with self.subTest(format=photo_format, exif=exif):
                    self.assertUpright(cleaned(encode(drawing(), photo_format, exif=exif)))

    def test_a_photo_with_a_hole_in_it_is_rejected(self):
        photo = encode(drawing((400, 800)), 'PNG')
        middle = len(photo) // 2
        with self.assertRaisesMessage(ValidationError, NOT_A_PHOTO):
            cleaned(photo[:middle] + photo[middle + 10:])

    def test_it_is_turned_even_if_its_tags_cannot_be_written_again(self):
        photo = phone_photo('JPEG', orientation=6)
        with patch('PIL.Image.Exif.tobytes', side_effect=struct.error):
            self.assertUpright(cleaned(photo))

    def test_the_color_profile_is_kept(self):
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        for photo_format in EXTENSIONS:
            with self.subTest(format=photo_format):
                content = cleaned(encode(drawing(), photo_format, icc_profile=profile))

                self.assertEqual(opened(content).info['icc_profile'], profile)

    def test_a_palette_keeps_its_transparency_and_is_reduced_smoothly(self):
        image = Image.linear_gradient('L').resize((2000, 1000)).convert('P')
        small = opened(cleaned(encode(image.crop((0, 0, 400, 200)), 'PNG', transparency=0)))
        self.assertEqual((small.mode, small.info['transparency']), ('P', 0))

        # Reducidas a saltos, las rayas seguirían siendo blancas y negras; bien reducidas, salen grises.
        stripes = Image.new('P', (2000, 100), 0)
        stripes.putpalette([0, 0, 0, 255, 255, 255])
        for x in range(0, 2000, 2):
            stripes.paste(1, (x, 0, x + 1, 100))
        reduced = opened(cleaned(encode(stripes, 'PNG'))).convert('L')
        self.assertEqual(reduced.size, (1600, 80))
        self.assertTrue(any(reduced.histogram()[1:255]))

    def test_several_shots_in_one_file_become_one_still_photo(self):
        other = Image.new('RGB', (40, 80), 'black')
        for photo_format, stored_as in {'MPO': 'JPEG', 'PNG': 'PNG', 'WEBP': 'WEBP'}.items():
            with self.subTest(format=photo_format):
                photo = encode(drawing(), photo_format, save_all=True, append_images=[other])
                self.assertEqual(opened(photo).n_frames, 2)

                content = cleaned(photo)

                self.assertEqual(opened(content).format, stored_as)
                self.assertEqual(getattr(opened(content), 'n_frames', 1), 1)
                self.assertUpright(content)

    def test_other_formats_are_not_even_decoded(self):
        gif = encode(drawing(), 'GIF')
        with patch('PIL.ImageFile.ImageFile.load') as load, self.assertRaisesMessage(ValidationError, NOT_A_PHOTO):
            cleaned(gif)
        load.assert_not_called()

    @patch('users.photos.MAX_IMAGE_MEGAPIXELS', 2)
    def test_too_many_pixels(self):
        huge = Image.new('L', (3200, 1600))  # 5 megapíxeles
        with self.assertRaisesMessage(ValidationError, 'La imagen supera el límite de 2 megapíxeles.'):
            cleaned(encode(huge, 'PNG'))

        # Un JPEG igual de grande se lee ya reducido, así que cabe.
        self.assertEqual(opened(cleaned(encode(huge, 'JPEG'))).size, (1600, 800))

    def test_every_photo_field_goes_through_here(self):
        fields = [
            field for model in apps.get_models() for field in model._meta.get_fields()
            if isinstance(field, models.ImageField)
        ]

        self.assertEqual(len(fields), 3)
        for field in fields:
            self.assertIsInstance(field, PhotoField, field)


class StoredPhotosMixin(PhotoAssertions):

    def run_command(self, *args):
        output = io.StringIO()
        call_command('clean_stored_photos', *args, stdout=output)
        return output.getvalue()

    def boot(self, value, day=28):
        """El paso del arranque con CLEAN_STORED_PHOTOS, a las 22:00 de ese día en Colombia (en UTC ya es otro)"""
        output = io.StringIO()
        moment = datetime(2026, 12, day + 1, 3, 0, tzinfo=timezone.utc)
        with patch.dict(os.environ, CLEAN_STORED_PHOTOS=value), \
                patch('django.utils.timezone.now', return_value=moment):
            command = boot_tasks.Command(stdout=output, stderr=output)
            command.run_step(command.steps()[-1])
        return output.getvalue()


class CleanStoredPhotosTests(StoredPhotosMixin, SimpleTestCase):
    """clean_stored_photos en el disco local"""

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        disk = {'BACKEND': 'django.core.files.storage.FileSystemStorage', 'OPTIONS': {'location': f'{folder}/media'}}
        self.enterContext(self.settings(STORAGES={'default': disk, 'staticfiles': STATIC}, USE_S3=False))

    def store(self, files):
        for name, content in files.items():
            self.assertEqual(default_storage.save(name, ContentFile(content)), name)

    def contents(self):
        contents = {}
        for name in stored_files():
            with default_storage.open(name) as file:
                contents[name] = file.read()
        return contents

    def test_without_photos(self):
        self.assertIn('Files: 0. Photos with a location: 0.', self.run_command())

    def test_it_only_counts_by_default(self):
        self.store({
            'avatars/a.jpg': phone_photo('JPEG'),
            'reviews/b.png': phone_photo('PNG', xmp=False),
            'portfolio/worker_1/portfolio/worker_1/c.webp': phone_photo('WEBP', exif=False),
            'avatars/sin_datos.jpg': encode(drawing(), 'JPEG'),
            'avatars/nota.txt': b'esto no es una foto',
        })
        before = self.contents()

        output = self.run_command()

        self.assertIn('Files: 5. Photos with a location: 3.', output)
        self.assertIn('Nothing was changed.', output)
        self.assertEqual(self.contents(), before)

    def test_rewrite_cleans_them_under_the_same_name(self):
        located = {
            'avatars/a.jpg': phone_photo('JPEG', orientation=6),
            'reviews/b.png': phone_photo('PNG', orientation=6, xmp=False),
            'portfolio/worker_1/c.webp': phone_photo('WEBP', orientation=6),
        }
        others = {
            'avatars/sin_datos.jpg': encode(drawing(), 'JPEG'),
            'avatars/nota.txt': b'esto no es una foto',
        }
        self.store({**located, **others})

        output = self.run_command('--rewrite')

        self.assertIn('Photos with a location: 3.', output)
        after = self.contents()
        self.assertEqual(set(after), {*located, *others})
        for name in located:
            with self.subTest(name=name):
                self.assertOnlyTheImage(after[name])
                self.assertUpright(after[name])
        for name, content in others.items():
            self.assertEqual(after[name], content)
        self.assertIn('Photos with a location: 0.', self.run_command())

    def test_a_photo_that_cannot_be_cleaned_is_left_and_reported(self):
        photo = phone_photo('JPEG')
        self.store({'avatars/cortada.jpg': photo[:len(photo) * 3 // 4], 'avatars/entera.jpg': photo})
        before = self.contents()

        with self.assertRaisesMessage(CommandError, 'Photos that still have a location: 1.'):
            self.run_command('--rewrite')

        after = self.contents()
        self.assertEqual(after['avatars/cortada.jpg'], before['avatars/cortada.jpg'])
        self.assertOnlyTheImage(after['avatars/entera.jpg'])

    def test_a_boot_that_runs_out_of_time_leaves_the_rest_to_the_next_one(self):
        self.store({'avatars/a.jpg': phone_photo('JPEG'), 'avatars/b.jpg': phone_photo('JPEG')})

        def out_of_time(photo):
            raise boot_tasks.StepTimeout

        attempts = iter([clean_photo, out_of_time])
        with patch(
            'users.management.commands.clean_stored_photos.clean_photo', side_effect=lambda photo: next(attempts)(photo)
        ):
            output = self.boot('2026-12-28')

        # El log dice hasta dónde llegó.
        self.assertEqual(output.count('Stored again without its location: avatars/'), 1)
        self.assertIn('WARN: stopped after 4m: stored photos not all cleaned', output)

        output = self.boot('2026-12-28')

        self.assertIn('Files: 2. Photos with a location: 1.', output)
        self.assertNotIn('WARN', output)
        after = self.contents()
        for name in ('avatars/a.jpg', 'avatars/b.jpg'):
            self.assertOnlyTheImage(after[name])

    def test_a_photo_that_cannot_be_cleaned_does_not_make_every_boot_try_again(self):
        photo = phone_photo('JPEG')
        self.store({'avatars/cortada.jpg': photo[:len(photo) * 3 // 4]})

        output = self.boot('2026-12-28')

        self.assertIn('avatars/cortada.jpg: El archivo no es una foto', output)
        self.assertIn('WARN: stored photos not all cleaned', output)
        self.assertIn('Already done on 2026-12-28', self.boot('2026-12-28'))


class _Body(io.BytesIO):
    def stream(self, **kwargs):
        yield self.read()


class FakeBucket:
    """Lo justo de la API de S3 para listar, leer y escribir objetos en memoria"""

    def __init__(self, objects):
        self.objects = objects
        self.writes = []

    def send(self, request):
        url = urllib.parse.urlsplit(request.url)
        key = urllib.parse.unquote(url.path).partition('/findmyworker/')[2]
        status, headers, body = 200, {}, b''
        if request.method not in ('GET', 'HEAD'):
            self.writes.append((request.method, key, request.headers))
        if request.method == 'PUT':
            self.objects[key] = request.body.read()
        elif not key:
            body = self._list(dict(urllib.parse.parse_qsl(url.query))['prefix'])
        elif key in self.objects:
            headers, body = {'Content-Length': str(len(self.objects[key]))}, self.objects[key]
        else:
            status = 404
        return AWSResponse(request.url, status, headers, _Body(b'' if request.method == 'HEAD' else body))

    def _list(self, prefix):
        inside = [key.removeprefix(prefix) for key in self.objects if key.startswith(prefix)]
        files = ''.join(f'<Contents><Key>{prefix}{key}</Key></Contents>' for key in inside if '/' not in key)
        folders = ''.join(
            f'<CommonPrefixes><Prefix>{prefix}{folder}/</Prefix></CommonPrefixes>'
            for folder in sorted({key.partition('/')[0] for key in inside if '/' in key})
        )
        return f'<ListBucketResult><IsTruncated>false</IsTruncated>{files}{folders}</ListBucketResult>'.encode()


class CleanStoredPhotosInTheBucketTests(StoredPhotosMixin, SimpleTestCase):
    """clean_stored_photos con los ajustes de producción y un bucket simulado"""

    def setUp(self):
        loaded = load_settings(**SUPABASE_ENV)
        aws = {name: getattr(loaded, name) for name in dir(loaded) if name.startswith('AWS_')}
        self.enterContext(self.settings(STORAGES=loaded.STORAGES, MEDIA_URL=loaded.MEDIA_URL, USE_S3=True, **aws))
        self.bucket = FakeBucket({
            'media/avatars/a.webp': phone_photo('WEBP', orientation=6),
            'media/portfolio/worker_1/b.jpg': encode(drawing(), 'JPEG'),
        })
        self.requests = self.enterContext(
            patch('botocore.httpsession.URLLib3Session.send', side_effect=self.bucket.send)
        )

    def test_it_only_reads_by_default(self):
        self.assertIn('Files: 2. Photos with a location: 1.', self.run_command())
        self.assertEqual(self.bucket.writes, [])

    def test_rewrite_replaces_the_object_in_one_step(self):
        self.run_command('--rewrite')

        # Sin borrarlo antes: si algo falla a medias, la foto sigue ahí.
        [(method, key, headers)] = self.bucket.writes
        self.assertEqual((method, key), ('PUT', 'media/avatars/a.webp'))
        self.assertEqual(headers['Content-Type'], b'image/webp')
        self.assertEqual(headers['Cache-Control'], b'max-age=86400')
        self.assertOnlyTheImage(self.bucket.objects['media/avatars/a.webp'])
        self.assertUpright(self.bucket.objects['media/avatars/a.webp'])

    def test_the_boot_rewrites_them_once_on_the_day_it_is_asked(self):
        note = 'media/clean_stored_photos.txt'
        output = self.boot('2026-12-28')

        self.assertIn('Stored again without its location: avatars/a.webp', output)
        self.assertIn('Files: 2. Photos with a location: 1.', output)
        self.assertNotIn('WARN', output)
        self.assertEqual([key for _method, key, _headers in self.bucket.writes], ['media/avatars/a.webp', note])
        self.assertOnlyTheImage(self.bucket.objects['media/avatars/a.webp'])

        # Los demás arranques de ese día, también al despertar, solo leen la nota.
        self.requests.reset_mock()
        output = self.boot('2026-12-28')

        self.assertIn('Already done on 2026-12-28 (clean_stored_photos.txt). No photo was read.', output)
        asked_for = {urllib.parse.urlsplit(call.args[0].url).path for call in self.requests.call_args_list}
        self.assertEqual(asked_for, {f'/storage/v1/s3/findmyworker/{note}'})
        self.assertEqual(len(self.bucket.writes), 2)

        # Con la fecha de otro día se repite, y la nota no cuenta como una foto.
        self.assertIn('Files: 2. Photos with a location: 0.', self.boot('2026-12-29', day=29))
        self.assertEqual(self.bucket.objects[note], b'2026-12-29')

    def test_on_any_other_day_the_boot_asks_the_bucket_for_nothing(self):
        # Olvidar la variable, o escribirla mal, no puede alargar los arranques siguientes.
        for value in ('2026-12-27', '2026-12-29', '28/12/2026', '2026-12-28T22:00', 'hoy', ' '):
            with self.subTest(value=value):
                output = self.boot(value)

                self.assertIn('No photo was read.', output)
                self.assertIn('2026-12-28', output)
                self.assertNotIn('WARN', output)
        self.requests.assert_not_called()
