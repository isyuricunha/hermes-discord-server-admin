"""Static attachment validation for offline previews and multipart uploads."""

import os
import re


class AttachmentError(ValueError):
    """Invalid attachment input."""


def filenames(paths):
    names=[]
    for path in paths:
        if not isinstance(path,str) or not path.strip() or len(path)>4096 or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://",path):
            raise AttachmentError("Attachments must be nonempty local file paths.")
        name=os.path.basename(path)
        if not name or name in (".","..") or any(ord(c)<32 or ord(c)==127 for c in path):
            raise AttachmentError("Attachment filename contains invalid control characters or is empty.")
        if name in names:
            raise AttachmentError("Attachment filenames must be distinct.")
        names.append(name)
    return names


def upload_paths(args):
    single=args.get("file_path")
    if "file_paths" in args:
        if single is not None:
            raise AttachmentError("Use file_path or file_paths, not both.")
        paths=args["file_paths"]
        if not isinstance(paths,list) or not 1<=len(paths)<=10:
            raise AttachmentError("file_paths must contain 1 to 10 local paths.")
    else:
        paths=[] if single is None else [single]
    filenames(paths)
    return paths


def metadata(paths):
    return [{"id":i,"filename":name} for i,name in enumerate(filenames(paths))]
