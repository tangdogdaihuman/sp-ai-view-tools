"""Orthographic pan compensation in Painter scene units."""


def compensate(anchor, camera):
    if "ortho" not in str(camera.get("projection_type", "")).lower():
        return anchor
    position = camera.get("position")
    center = anchor.get("target")
    axes = anchor.get("gizmo_axes")
    if not (position and center and axes):
        return anchor
    delta = [a - b for a, b in zip(position, center)]
    normal = axes[2]
    depth = sum(a * b for a, b in zip(delta, normal))
    pan = [a - depth * b for a, b in zip(delta, normal)]
    return dict(anchor, offset=[a + b for a, b in zip(anchor["offset"], pan)])


def valid_samples(samples):
    # Ignore isolated UI cursors / specks on a failed render.
    values = sorted(samples)
    if len(values) < 16:
        return False
    margin = max(1, len(values) // 100)
    return values[-1 - margin] - values[margin] >= 5
