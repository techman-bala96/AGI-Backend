"""Register album roles from face samples — uses repository ports (DIP)."""
import numpy as np

from ..models.models import Face, IdentityRegistration
from ..repositories.identity_repository import IdentityRegistrationRepository
from ..repositories.image_repository import ImageRepository


class PersonRegistrationService:
    @staticmethod
    async def register_role(
        album_id: int,
        role_name: str,
        face_ids: list[int],
        images: ImageRepository,
        identities: IdentityRegistrationRepository,
    ):
        faces = await images.faces_by_ids(face_ids)
        if not faces:
            return None
        embeddings = np.array([np.asarray(f.embedding) for f in faces])
        avg_embedding = np.mean(embeddings, axis=0)
        avg_embedding /= np.linalg.norm(avg_embedding)
        sample_image_ids = list({f.image_id for f in faces})

        ident = IdentityRegistration(
            album_id=album_id,
            label=role_name,
            face_embeddings_avg=avg_embedding.tolist(),
            sample_image_ids=sample_image_ids,
        )
        await identities.add(ident)
        await identities.flush()

        album_images = await images.list_by_album(album_id)
        album_image_ids = [img.id for img in album_images]
        all_faces = await images.list_faces_for_image_ids(album_image_ids)
        for face in all_faces:
            emb = np.asarray(face.embedding)
            sim = float(np.dot(emb, avg_embedding))
            if sim > 0.6:
                face.identity_id = ident.id
                face.confidence = sim
        await images.commit()
        return avg_embedding.tolist()


person_registration_service = PersonRegistrationService()
