"""Atomic content lifecycle. No external storage calls inside the database transaction."""

import math
from dataclasses import replace
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from tomateto.dataaccess.schema import media_assets, post_images
from tomateto.service_kit.errors import SharedDomainError as DomainError
from tomateto.service_kit.principal import ContentPrincipal as Principal
from tomateto.service_kit.transaction import TransactionManager
from tomateto.services.content.business.contracts import (
    PostInput,
    TimeSource,
    WritePolicy,
    invalid,
    rejected_upload,
    validate_bigint,
)
from tomateto.services.content.dataaccess.dish_repo import DishRepository
from tomateto.services.content.dataaccess.media_cleanup_repo import MediaCleanupRepository
from tomateto.services.content.dataaccess.media_upload_repo import (
    MediaUploadRepository,
    UploadRejectedError,
)
from tomateto.services.content.dataaccess.post_projection import PostProjection
from tomateto.services.content.dataaccess.post_repo import PostRepository
from tomateto.services.content.dataaccess.restaurant_repo import RestaurantRepository
from tomateto.services.content.domain.normalization import normalize_name
from tomateto.services.content.domain.records import PostImageRecord, PostRecord
from tomateto.services.content.events import ContentEvents


def validate_coordinates(
    latitude: float | None, longitude: float | None, *, require_pair: bool = True
) -> None:
    for field, number, limit in [
        ("latitude", latitude, 90),
        ("longitude", longitude, 180),
    ]:
        if number is not None and (not math.isfinite(number) or abs(number) > limit):
            raise invalid(field, "LOCATION_INVALID")
    if require_pair and (latitude is None) != (longitude is None):
        raise invalid("latitude", "LOCATION_INVALID")


def validate_input(value: PostInput, *, creating: bool) -> None:
    if creating and value.dish_name is None:
        raise invalid("dishName", "REQUIRED_FIELD")
    if value.dish_name is not None:
        try:
            normalize_name(value.dish_name)
        except ValueError:
            raise invalid("dishName", "REQUIRED_FIELD") from None
    if value.restaurant_id is not None:
        validate_bigint(value.restaurant_id, "restaurantId")
    validate_coordinates(value.latitude, value.longitude, require_pair=creating)
    if value.images is not None:
        if len(value.images) > 5:
            raise invalid("images", "IMAGE_LIMIT")
        positions, tickets, existing = set(), set(), set()
        for image in value.images:
            if type(image.position) is not int or image.position < 0 or image.position in positions:
                raise invalid("images", "POSITION_INVALID")
            positions.add(image.position)
            if (image.image_id is None) == (image.upload_id is None):
                raise invalid("images", "IMAGE_REFERENCE_INVALID")
            if image.image_id is not None:
                if creating or image.image_id in existing:
                    raise invalid("images", "IMAGE_REFERENCE_INVALID")
                existing.add(image.image_id)
            if image.upload_id is not None:
                if image.upload_id in tickets:
                    raise invalid("images", "IMAGE_REFERENCE_INVALID")
                tickets.add(image.upload_id)


class PostLifecycleService:
    def __init__(self, session: Session, policy: WritePolicy, clock: TimeSource) -> None:
        self.session, self.policy, self.clock = session, policy, clock

    def resolve_restaurant(self, value: PostInput) -> int | None:
        repo = RestaurantRepository(self.session)
        if value.restaurant_id is not None:
            if repo.find_by_id(value.restaurant_id) is None:
                raise invalid("restaurantId", "RESOURCE_MISSING")
            return value.restaurant_id
        if value.restaurant_name and value.restaurant_name.strip():
            # User decision: no guessed deduplication, even within 100 metres.
            return repo.create(
                value.restaurant_name,
                value.address,
                latitude=value.latitude,
                longitude=value.longitude,
            ).id
        return None

    def create_post(self, principal: Principal | None, value: PostInput) -> PostRecord:
        owner = self.policy.authorize_write(principal, "createPost")
        validate_input(value, creating=True)

        def write() -> PostRecord:
            if value.dish_name is None:
                raise invalid("dishName", "REQUIRED_FIELD")
            dish = DishRepository(self.session).upsert(value.dish_name)
            restaurant_id = self.resolve_restaurant(value)
            now = self.clock.now()
            projection = PostProjection(self.session)
            post_id = projection.allocate_id("posts")
            record = PostRecord(
                id=post_id,
                user_id=owner,
                dish_id=dish.id,
                restaurant_id=restaurant_id,
                caption=value.caption or None,
                feeling=value.feeling or None,
                location_name=value.restaurant_name or None,
                location_address=value.address or None,
                latitude=value.latitude,
                longitude=value.longitude,
                price_range=value.price_range,
                recipe_ingredients=(value.recipe.ingredients or []) if value.recipe else [],
                recipe_steps=(value.recipe.instructions or []) if value.recipe else [],
                is_hidden=False,
                created_at=now,
                updated_at=now,
            )
            saved = PostRepository(self.session).save(record)
            images = []
            for index, item in enumerate(value.images or []):
                if item.upload_id is None:
                    raise invalid(f"images.{index}", "IMAGE_REFERENCE_INVALID")
                try:
                    asset = MediaUploadRepository(self.session).consume(
                        item.upload_id, owner, "POST", now
                    )
                except UploadRejectedError as error:
                    raise rejected_upload(f"images.{index}", str(error)) from None
                images.append(
                    PostImageRecord(
                        projection.allocate_id("post_images"), post_id, asset.id, item.position
                    )
                )
            PostRepository(self.session).replace_images(post_id, images)
            ContentEvents.publish_post_created(self.session, saved)
            return saved

        return TransactionManager(self.session).run(write)

    def mark_cleanup(self, ids: list[UUID]) -> None:
        if not ids:
            return
        self.session.execute(
            update(media_assets).where(media_assets.c.id.in_(ids)).values(state="DELETE_PENDING")
        )
        # Caller holds the asset locks; state and queue commit together.
        MediaCleanupRepository(self.session).enqueue(ids)

    def update_post(
        self, principal: Principal | None, post_id: int, value: PostInput
    ) -> PostRecord:
        owner = self.policy.authorize_write(principal, "updatePost")
        validate_bigint(post_id, "id")
        validate_input(value, creating=False)

        def write() -> PostRecord:
            repo = PostRepository(self.session)
            previous = repo.find_by_id(post_id, for_update=True)
            if previous is None:
                raise DomainError("NOT_FOUND")
            self.policy.authorize_write(principal, "updatePost", previous.user_id)
            latitude = value.latitude if value.latitude is not None else previous.latitude
            longitude = value.longitude if value.longitude is not None else previous.longitude
            # Patch scalars are checked as a complete pair only after merging stored values.
            validate_coordinates(latitude, longitude)
            changed = previous
            if value.dish_name is not None:
                changed = replace(
                    changed, dish_id=DishRepository(self.session).upsert(value.dish_name).id
                )

            # Explicit null and omitted scalar both preserve the stored value (decision 1A).
            def scalar_text(old: str | None, new: str | None) -> str | None:
                return old if new is None else new or None

            changed = replace(
                changed,
                caption=scalar_text(previous.caption, value.caption),
                feeling=scalar_text(previous.feeling, value.feeling),
                location_address=scalar_text(previous.location_address, value.address),
                location_name=scalar_text(previous.location_name, value.restaurant_name),
                price_range=value.price_range
                if value.price_range is not None
                else previous.price_range,
                latitude=latitude,
                longitude=longitude,
            )
            if value.restaurant_id is not None or (
                value.restaurant_name and value.restaurant_name != previous.location_name
            ):
                current = (
                    RestaurantRepository(self.session).find_by_id(previous.restaurant_id)
                    if previous.restaurant_id is not None and value.restaurant_id is None
                    else None
                )
                # Echoing the current reference is not a request to create another restaurant.
                # This does not deduplicate names against the rest of the catalog.
                restaurant_id = (
                    current.id
                    if current is not None
                    and value.restaurant_name is not None
                    and value.restaurant_name.strip() == current.name.strip()
                    else self.resolve_restaurant(
                        value.model_copy(update={"latitude": latitude, "longitude": longitude})
                    )
                )
                changed = replace(changed, restaurant_id=restaurant_id)
            if value.recipe is not None:
                changed = replace(
                    changed,
                    recipe_ingredients=value.recipe.ingredients
                    if value.recipe.ingredients is not None
                    else previous.recipe_ingredients,
                    recipe_steps=value.recipe.instructions
                    if value.recipe.instructions is not None
                    else previous.recipe_steps,
                )
            image_changed = False
            if value.images is not None:
                old = list(
                    self.session.execute(
                        select(post_images)
                        .where(post_images.c.post_id == post_id)
                        .order_by(post_images.c.position)
                    ).mappings()
                )
                old_by_id = {row["id"]: row for row in old}
                retained = {i.image_id for i in value.images if i.image_id is not None}
                if not retained.issubset(old_by_id):
                    raise invalid("images", "IMAGE_REFERENCE_INVALID")
                all_assets = {row["media_id"] for row in old} | {
                    i.upload_id for i in value.images if i.upload_id is not None
                }
                if all_assets:
                    # A stable lock order avoids inversions across different posts/upload lists.
                    self.session.execute(
                        select(media_assets.c.id)
                        .where(media_assets.c.id.in_(all_assets))
                        .order_by(media_assets.c.id)
                        .with_for_update()
                    ).all()
                projection = PostProjection(self.session)
                final = []
                for index, item in enumerate(value.images):
                    if item.image_id is not None:
                        row = old_by_id[item.image_id]
                        final.append(
                            PostImageRecord(row["id"], post_id, row["media_id"], item.position)
                        )
                    else:
                        if item.upload_id is None:
                            raise invalid(f"images.{index}")
                        try:
                            asset = MediaUploadRepository(self.session).consume(
                                item.upload_id, owner, "POST", self.clock.now()
                            )
                        except UploadRejectedError as error:
                            raise rejected_upload(f"images.{index}", str(error)) from None
                        final.append(
                            PostImageRecord(
                                projection.allocate_id("post_images"),
                                post_id,
                                asset.id,
                                item.position,
                            )
                        )
                before = [(r["id"], r["media_id"], r["position"]) for r in old]
                after = [
                    (r.id, r.media_id, r.position) for r in sorted(final, key=lambda r: r.position)
                ]
                image_changed = before != after
                if image_changed:
                    repo.replace_images(post_id, final)
                    self.mark_cleanup([r["media_id"] for r in old if r["id"] not in retained])
            if changed == previous and not image_changed:
                return previous
            saved = repo.update(
                replace(
                    changed,
                    updated_at=self.clock.now(),
                    content_revision=previous.content_revision + 1,
                )
            )
            ContentEvents.publish_post_updated(self.session, saved)
            return saved

        return TransactionManager(self.session).run(write)

    def delete_post(self, principal: Principal | None, post_id: int) -> bool:
        self.policy.authorize_write(principal, "deletePost")
        validate_bigint(post_id, "id")

        def write() -> bool:
            repo = PostRepository(self.session)
            post = repo.find_by_id(post_id, for_update=True)
            if post is None:
                return True
            self.policy.authorize_write(principal, "deletePost", post.user_id)
            ids = list(
                self.session.scalars(
                    select(post_images.c.media_id).where(post_images.c.post_id == post_id)
                )
            )
            if ids:
                self.session.execute(
                    select(media_assets.c.id)
                    .where(media_assets.c.id.in_(ids))
                    .order_by(media_assets.c.id)
                    .with_for_update()
                ).all()
            repo.delete(post_id)
            self.mark_cleanup(ids)
            ContentEvents.publish_post_deleted(self.session, post_id)
            return True

        return TransactionManager(self.session).run(write)
