"""Read-only import for the agent's fresh HWPX output; never open a document for write."""
from hwp_hwpx_copy import unsigned_hwpx


def prepare_copy(path, original, workspace):
    """Return an editable HWPX package and whether original signature markers were seen.

    The caller binds proposals and publication to the original bytes, not to this
    intermediate. Neither import path verifies a signer or transfers approval.
    """
    suffix = path.suffix.lower()
    if suffix == '.hwpx':
        return unsigned_hwpx(original)
    if suffix == '.hwp':
        from hwp_binary_copy import convert_hwp5

        package, signed = convert_hwp5(original, workspace=workspace)
        working, package_signed = unsigned_hwpx(package)
        return working, signed or package_signed
    raise ValueError('원본은 .hwp(HWP5) 또는 .hwpx, 새 검토본은 .hwpx여야 합니다.')
