import numpy as np
from sqlalchemy import select
from ..models.models import Face, Image as DBImage, IdentityRegistration


class PersonRegistrationService:
    @staticmethod
    async def register_role(album_id: int, role_name: str, face_ids: list[int], db):
        result = await db.execute(select(Face).where(Face.id.in_(face_ids)))
        faces = result.scalars().all()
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
        db.add(ident)
        await db.flush()

        img_result = await db.execute(select(DBImage).where(DBImage.album_id == album_id))
        album_images = img_result.scalars().all()
        album_image_ids = [img.id for img in album_images]
        face_result = await db.execute(select(Face).where(Face.image_id.in_(album_image_ids)))
        all_faces = face_result.scalars().all()
        for face in all_faces:
            emb = np.asarray(face.embedding)
            sim = float(np.dot(emb, avg_embedding))
            if sim > 0.6:
                face.identity_id = ident.id
                face.confidence = sim
        await db.commit()
        return avg_embedding.tolist()


person_registration_service = PersonRegistrationService()
