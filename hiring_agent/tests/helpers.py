"""People and reviews in the database, for the tests of the toolbox and of the endpoints."""
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point

from mcp_server.zones import coordinates
from orders.models import Review, ServiceOrder
from users.models import WorkerProfile
from users.public_location import public_point

User = get_user_model()


def make_person(name, role='CLIENT', **values):
    return User.objects.create_user(
        email=f'{name.lower()}@agente.test', password='solo-para-esta-prueba', role=role, first_name=name, **values,
    )


def make_worker(name, profession='PLUMBER', bio='Destapo sanitarios y arreglo fugas de agua', zone='gaira', **values):
    """A worker who can be hired, unless `values` says something else."""
    user = make_person(name, role='WORKER', last_name='Rueda')
    latitude, longitude = coordinates(zone)
    location = Point(longitude, latitude, srid=4326)
    values = {'is_verified': True, 'hourly_rate': 45_000, 'average_rating': '4.80', 'years_experience': 12, **values}
    WorkerProfile.objects.filter(user=user).update(
        profession=profession, bio=bio, location=location, public_location=public_point(location, user.pk), **values,
    )
    return WorkerProfile.objects.get(user=user)


def make_review(worker, client, comment, rating=5):
    order = ServiceOrder.objects.create(client=client, worker=worker, description='Un arreglo', status='COMPLETED')
    return Review.objects.create(service_order=order, rating=rating, comment=comment)
