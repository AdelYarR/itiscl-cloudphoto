import os
import sys
import uuid
import boto3
from uuid6 import uuid7

ENDPOINT = "https://storage.yandexcloud.net"
REGION = "ru-central1"


def err(msg: str) -> int:
    print(msg, file=sys.stderr)
    return 1


def make_client():
    return boto3.client(
        "s3",
        endpoint_url=ENDPOINT,
        region_name=REGION,
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
    )


def meta_bucket() -> str:
    return os.environ["META_BUCKET"]


def photos_bucket() -> str:
    return os.environ["PHOTOS_BUCKET"]


def list_all(s3, bucket: str, prefix: str):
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


def album_exists(s3, album_id: str) -> bool:
    try:
        s3.head_object(Bucket=meta_bucket(), Key=f"albums/{album_id}")
        return True
    except Exception:
        return False


def photo_meta_exists(s3, album_id: str, photo_id: str) -> bool:
    try:
        s3.head_object(Bucket=meta_bucket(), Key=f"photos/{album_id}/{photo_id}")
        return True
    except Exception:
        return False


def add_album(s3, name: str) -> int:
    album_id = str(uuid7())
    s3.put_object(
        Bucket=meta_bucket(),
        Key=f"albums/{album_id}",
        Body=name.encode("utf-8"),
    )
    return 0


def list_albums(s3) -> int:
    for key in list_all(s3, meta_bucket(), "albums/"):
        album_id = key.split("/", 1)[1]
        obj = s3.get_object(Bucket=meta_bucket(), Key=key)
        name = obj["Body"].read().decode("utf-8")
        print(f"{album_id}\t{name}")
    return 0


def add_photo(s3, album_id: str, photo_name: str, path: str) -> int:
    if not os.path.isfile(path):
        return err(f"Файл не найден: {path}")
    if not album_exists(s3, album_id):
        return err(f"Альбом не найден: {album_id}")

    photo_id = str(uuid7())
    with open(path, "rb") as f:
        s3.put_object(
            Bucket=photos_bucket(),
            Key=f"photos/{photo_id}",
            Body=f,
        )
    s3.put_object(
        Bucket=meta_bucket(),
        Key=f"photos/{album_id}/{photo_id}",
        Body=photo_name.encode("utf-8"),
    )
    return 0


def list_photos(s3, album_id: str) -> int:
    if not album_exists(s3, album_id):
        return err(f"Альбом не найден: {album_id}")

    for key in list_all(s3, meta_bucket(), f"photos/{album_id}/"):
        photo_id = key.split("/")[-1]
        obj = s3.get_object(Bucket=meta_bucket(), Key=key)
        name = obj["Body"].read().decode("utf-8")
        link = f"https://{photos_bucket()}/photos/{photo_id}"
        print(f"{photo_id}\t{name}\t{link}")
    return 0


def delete_photo(s3, album_id: str, photo_id: str) -> int:
    if not album_exists(s3, album_id):
        return err(f"Альбом не найден: {album_id}")
    if not photo_meta_exists(s3, album_id, photo_id):
        return err(f"Фотография не найдена: {photo_id}")

    s3.delete_object(Bucket=meta_bucket(), Key=f"photos/{album_id}/{photo_id}")
    s3.delete_object(Bucket=photos_bucket(), Key=f"photos/{photo_id}")
    return 0


def delete_album(s3, album_id: str) -> int:
    if not album_exists(s3, album_id):
        return err(f"Альбом не найден: {album_id}")

    keys = list(list_all(s3, meta_bucket(), f"photos/{album_id}/"))
    for key in keys:
        photo_id = key.split("/")[-1]
        s3.delete_object(Bucket=meta_bucket(), Key=key)
        s3.delete_object(Bucket=photos_bucket(), Key=f"photos/{photo_id}")

    s3.delete_object(Bucket=meta_bucket(), Key=f"albums/{album_id}")
    return 0


USAGE = """Использование:
  cloudphoto --add-album <имя>
  cloudphoto --list-albums
  cloudphoto --add-photo <id_альбома> <имя_фото> <путь>
  cloudphoto --list-photos <id_альбома>
  cloudphoto --delete-photo <id_альбома> <id_фотографии>
  cloudphoto --delete-album <id_альбома>
  cloudphoto --help
"""


def main(argv) -> int:
    if not argv or argv[0] in ("--help", "-h"):
        print(USAGE)
        return 0

    cmd, args = argv[0], argv[1:]

    try:
        s3 = make_client()
    except KeyError as e:
        return err(f"Не задана переменная окружения: {e}")

    if cmd == "--add-album":
        if len(args) != 1:
            return err("Ожидается: --add-album <имя>")
        return add_album(s3, args[0])

    if cmd == "--list-albums":
        if len(args) != 0:
            return err("Ожидается: --list-albums")
        return list_albums(s3)

    if cmd == "--add-photo":
        if len(args) != 3:
            return err("Ожидается: --add-photo <id_альбома> <имя_фото> <путь>")
        return add_photo(s3, args[0], args[1], args[2])

    if cmd == "--list-photos":
        if len(args) != 1:
            return err("Ожидается: --list-photos <id_альбома>")
        return list_photos(s3, args[0])

    if cmd == "--delete-photo":
        if len(args) != 2:
            return err("Ожидается: --delete-photo <id_альбома> <id_фотографии>")
        return delete_photo(s3, args[0], args[1])

    if cmd == "--delete-album":
        if len(args) != 1:
            return err("Ожидается: --delete-album <id_альбома>")
        return delete_album(s3, args[0])

    return err(f"Неизвестная команда: {cmd}")
