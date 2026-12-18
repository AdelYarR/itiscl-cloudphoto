import io
import os
import requests
from flask import Flask, request, jsonify
from botocore.exceptions import ClientError
import boto3
from uuid6 import uuid7

ENDPOINT = "https://storage.yandexcloud.net"
REGION = "ru-central1"

app = Flask(__name__)

META_BUCKET = os.environ["META_BUCKET"]
PHOTOS_BUCKET = os.environ["PHOTOS_BUCKET"]
PUBLIC_BASE = os.environ.get("PUBLIC_BASE", f"https://{PHOTOS_BUCKET}")

s3 = boto3.client(
    "s3",
    endpoint_url=ENDPOINT,
    region_name=REGION,
    aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
)


def err(code: str, message: str, status: int):
    return jsonify({"error": {"code": code, "message": message}}), status


def list_all(bucket: str, prefix: str):
    token = None
    while True:
        kwargs = {"Bucket": bucket, "Prefix": prefix}
        if token:
            kwargs["ContinuationToken"] = token
        resp = s3.list_objects_v2(**kwargs)
        for obj in resp.get("Contents", []):
            yield obj["Key"]
        if not resp.get("IsTruncated"):
            break
        token = resp.get("NextContinuationToken")


def album_exists(album_id: str) -> bool:
    resp = s3.list_objects_v2(Bucket=META_BUCKET, Prefix=f"albums/{album_id}", MaxKeys=1)
    return resp.get("KeyCount", 0) > 0


def photo_meta_exists(album_id: str, photo_id: str) -> bool:
    resp = s3.list_objects_v2(
        Bucket=META_BUCKET, Prefix=f"photos/{album_id}/{photo_id}", MaxKeys=1
    )
    return resp.get("KeyCount", 0) > 0


def get_object_text(bucket: str, key: str) -> str:
    return s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8")


@app.route("/albums", methods=["POST"])
def create_album():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data.get("name"):
        return err("BAD_REQUEST", "Поле name обязательно", 400)
    name = str(data["name"])
    album_id = str(uuid7())
    s3.put_object(Bucket=META_BUCKET, Key=f"albums/{album_id}", Body=name.encode("utf-8"))
    return jsonify({"id": album_id, "name": name}), 201


@app.route("/albums", methods=["GET"])
def list_albums():
    albums = []
    for key in list_all(META_BUCKET, "albums/"):
        album_id = key.split("/", 1)[1]
        name = get_object_text(META_BUCKET, key)
        albums.append({"id": album_id, "name": name})
    albums.sort(key=lambda a: a["name"])
    return jsonify({"albums": albums}), 200


@app.route("/albums/<album_id>/photos", methods=["POST"])
def add_photo(album_id):
    if not album_exists(album_id):
        return err("NOT_FOUND", "Альбом не найден", 404)

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data.get("photo") or not data.get("url"):
        return err("BAD_REQUEST", "Поля photo и url обязательны", 400)

    photo_name = str(data["photo"])
    url = str(data["url"])

    try:
        resp = requests.get(url, timeout=30)
    except requests.RequestException:
        return err("BAD_GATEWAY", "Не удалось скачать изображение", 502)

    if resp.status_code != 200:
        return err("BAD_GATEWAY", "Не удалось скачать изображение", 502)

    ctype = (resp.headers.get("Content-Type") or "").lower()
    if not ctype.startswith("image/jpeg"):
        return err("UNSUPPORTED_MEDIA_TYPE", "Ожидается image/jpeg", 415)

    photo_id = str(uuid7())
    s3.put_object(
        Bucket=PHOTOS_BUCKET,
        Key=f"photos/{photo_id}",
        Body=resp.content,
        ContentType="image/jpeg",
    )
    s3.put_object(
        Bucket=META_BUCKET,
        Key=f"photos/{album_id}/{photo_id}",
        Body=photo_name.encode("utf-8"),
    )
    link = f"{PUBLIC_BASE}/photos/{photo_id}"
    return jsonify({"id": photo_id, "name": photo_name, "link": link}), 201


@app.route("/albums/<album_id>/photos", methods=["GET"])
def list_photos(album_id):
    if not album_exists(album_id):
        return err("NOT_FOUND", "Альбом не найден", 404)

    album_name = get_object_text(META_BUCKET, f"albums/{album_id}")
    photos = []
    for key in list_all(META_BUCKET, f"photos/{album_id}/"):
        photo_id = key.split("/")[-1]
        name = get_object_text(META_BUCKET, key)
        link = f"{PUBLIC_BASE}/photos/{photo_id}"
        photos.append({"id": photo_id, "name": name, "link": link})
    photos.sort(key=lambda p: p["name"])
    return jsonify({"id": album_id, "name": album_name, "photos": photos}), 200


@app.route("/albums/<album_id>/photos/<photo_id>", methods=["DELETE"])
def delete_photo(album_id, photo_id):
    if not album_exists(album_id) or not photo_meta_exists(album_id, photo_id):
        return err("NOT_FOUND", "Альбом или фотография не найдены", 404)
    s3.delete_object(Bucket=META_BUCKET, Key=f"photos/{album_id}/{photo_id}")
    s3.delete_object(Bucket=PHOTOS_BUCKET, Key=f"photos/{photo_id}")
    return "", 204


@app.route("/albums/<album_id>", methods=["DELETE"])
def delete_album(album_id):
    if not album_exists(album_id):
        return err("NOT_FOUND", "Альбом не найден", 404)

    keys = list(list_all(META_BUCKET, f"photos/{album_id}/"))
    for key in keys:
        photo_id = key.split("/")[-1]
        s3.delete_object(Bucket=META_BUCKET, Key=key)
        s3.delete_object(Bucket=PHOTOS_BUCKET, Key=f"photos/{photo_id}")
    s3.delete_object(Bucket=META_BUCKET, Key=f"albums/{album_id}")
    return "", 204


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
