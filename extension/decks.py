"""Attach a raised timber deck to the selected ground-floor opening."""

from math import ceil, pi

from .entrances import TREAD_DEPTH, platform_fits


BOARD_SLOT = 43
BEAM_SLOT = 44
POST_SLOT = 45
FOOT_SLOT = 46
FASCIA_SLOT = 47
STEP_SLOT = 48
DECK_SLOTS = (BOARD_SLOT, BEAM_SLOT, POST_SLOT, FOOT_SLOT, FASCIA_SLOT, STEP_SLOT)
BOARD_GAP = 0.006
FASCIA_THICKNESS = 0.022


def fit_deck(mesh, project, left, right, depth, foundation, rotation, outline, wall, plinth_projection=0):
    top = -0.022
    ground = -foundation
    rear = max(0.035, plinth_projection + 0.025)
    width = right - left
    if width < 0.80 or depth < 0.65 or depth - rear < 0.55 or top - ground < 0.17:
        return False
    steps = ceil((top - ground) / 0.17) - 1
    if not platform_fits(project, left, right, depth + steps * TREAD_DEPTH, outline, wall):
        return False
    if mesh.equipment:
        mesh.equipment.platform(wall, left, right, top, depth + steps * TREAD_DEPTH, 'deck')

    def part(slot, x0, x1, y0, y1, z0, z1, role, turn=False):
        if slot in mesh.slots:
            size_x, size_y = x1 - x0, y1 - y0
            angle = (0, 0, rotation[2] + pi / 2) if turn else rotation
            mesh.anchor_scales[len(mesh.anchors)] = (size_y, size_x, z1 - z0) if turn else (size_x, size_y, z1 - z0)
            mesh.anchors.append((project((x0 + x1) / 2, (z0 + z1) / 2, -(y0 + y1) / 2), angle, slot))
        else:
            loop = [project(x, 0, -y)[:2] for x, y in ((x0, y0), (x0, y1), (x1, y1), (x1, y0))]
            mesh.slab(loop, z0, z1, role)

    board_bottom = top - 0.033
    beam_bottom = board_bottom - 0.072
    foot_top = ground + 0.035
    deck_span = width - 2 * FASCIA_THICKNESS
    board_count = ceil((deck_span + BOARD_GAP) / (0.14 + BOARD_GAP))
    pitch = (deck_span + BOARD_GAP) / board_count
    for index in range(board_count):
        x = left + FASCIA_THICKNESS + index * pitch
        part(BOARD_SLOT, x, x + pitch - BOARD_GAP, rear, depth - FASCIA_THICKNESS,
             board_bottom, top, "Deck Board")

    beam_rows = ceil((depth - rear - 0.24) / 0.58)
    post_bays = ceil((width - 0.27) / 1.2)
    for row in range(beam_rows + 1):
        y = rear + 0.12 + (depth - rear - 0.24) * row / beam_rows
        part(BEAM_SLOT, left + 0.03, right - 0.03, y - 0.034, y + 0.034,
             beam_bottom, board_bottom, "Deck Frame")
        for column in range(post_bays + 1):
            x = left + 0.135 + (width - 0.27) * column / post_bays
            part(FOOT_SLOT, x - 0.12, x + 0.12, y - 0.10, y + 0.10, ground, foot_top, "Deck Footing")
            part(POST_SLOT, x - 0.038, x + 0.038, y - 0.038, y + 0.038, foot_top, beam_bottom, "Deck Frame")

    for x in (left, right - FASCIA_THICKNESS):
        part(FASCIA_SLOT, x, x + FASCIA_THICKNESS, rear, depth - FASCIA_THICKNESS,
             top - 0.105, top - 0.006, "Deck Fascia", turn=True)
    part(FASCIA_SLOT, left, right, depth - FASCIA_THICKNESS, depth, top - 0.105, top - 0.006, "Deck Fascia")
    # The stairs occupy only the opening's walking axis, leaving structure visible to either side.
    center = (left + right) / 2
    half_step = min(0.53, width / 2 - 0.045)
    rise = (top - ground) / (steps + 1)
    for index in range(steps):
        y = depth + index * TREAD_DEPTH
        part(STEP_SLOT, center - half_step, center + half_step, y, y + TREAD_DEPTH,
             ground, top - (index + 1) * rise, "Deck Fascia")
    mesh.drain_blockers[wall].append((left - 0.06, right + 0.06))
    return True
