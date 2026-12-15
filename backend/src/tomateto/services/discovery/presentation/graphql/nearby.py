"""GraphQL API for public nearby venues."""

from collections.abc import Callable
from typing import cast

import strawberry
from strawberry.types import Info

from tomateto.service_kit.errors import ErrorMapper
from tomateto.service_kit.graphql_context import RequestContext
from tomateto.services.discovery.business.nearby_service import NearbyService
from tomateto.services.discovery.presentation.graphql.assistant import LocationInput

NearbyFactory = Callable[[RequestContext], NearbyService]


@strawberry.type
class NearbyPlace:
    id: strawberry.ID
    name: str
    latitude: float | None
    longitude: float | None
    distance_meters: int


@strawberry.type
class NearbyPlacesResult:
    used_default_location: bool
    places: list[NearbyPlace]


@strawberry.type
class NearbyQuery:
    @strawberry.field
    def nearby_places(
        self, info: Info[RequestContext, None], location: LocationInput | None = None
    ) -> NearbyPlacesResult:
        try:
            request = info.context.request
            if request is None:
                raise RuntimeError("Missing request context")
            factory = cast(NearbyFactory, request.app.state.nearby_service_factory)
            coordinates = (location.latitude, location.longitude) if location is not None else None
            result = factory(info.context).find_nearby(coordinates)
            return NearbyPlacesResult(
                used_default_location=result.used_default_location,
                places=[
                    NearbyPlace(
                        id=strawberry.ID(str(place.restaurant.restaurant_id)),
                        name=place.restaurant.name,
                        latitude=place.restaurant.latitude,
                        longitude=place.restaurant.longitude,
                        distance_meters=place.distance_meters,
                    )
                    for place in result.places
                ],
            )
        except Exception as error:
            raise ErrorMapper().to_graphql_error(error) from None
