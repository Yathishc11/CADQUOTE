"""Pocket recognition on hand-built face graphs (no CAD kernel needed).

    cd backend && python3 -m unittest tests.test_pockets -v

The graphs describe simple blocks the way the B-rep adapter would: planar faces with
outward normals, cylinders with axes, bounding boxes, and which faces share an edge.
"""
import unittest

from app.services.pockets import FaceNode, find_pockets, summarise

Z = (0.0, 0.0, 1.0)


def floor(i=1, area=200.0, z=0.0, perim=60.0):
    return FaceNode(i, "plane", area, Z, z, bbox_min=(0, 0, z), bbox_max=(20, 10, z), perimeter_mm=perim)


def wall(i, normal, depth=8.0, z=0.0):
    return FaceNode(i, "plane", 100.0, normal, 0.0, bbox_min=(0, 0, z), bbox_max=(20, 10, z + depth))


def corner(i, r=3.0, depth=8.0, concave=True, z=0.0):
    return FaceNode(i, "cylinder", 40.0, Z, 0.0, radius_mm=r, concave=concave,
                    bbox_min=(0, 0, z), bbox_max=(3, 3, z + depth))


def closed_pocket(r=3.0, depth=8.0, with_corners=True):
    nodes = [floor(), wall(2, (1, 0, 0), depth), wall(3, (-1, 0, 0), depth), wall(4, (0, 1, 0), depth), wall(5, (0, -1, 0), depth)]
    adj = [(1, 2), (1, 3), (1, 4), (1, 5)]
    if with_corners:
        for k in range(4):
            nodes.append(corner(10 + k, r, depth))
            adj.append((1, 10 + k))
    # the block's top face runs around the pocket rim, so every wall also borders it
    ring = FaceNode(50, "plane", 900.0, Z, depth, bbox_min=(-10, -10, depth), bbox_max=(30, 20, depth))
    nodes.append(ring)
    adj += [(50, 2), (50, 3), (50, 4), (50, 5)]
    return nodes, adj


class PocketTests(unittest.TestCase):
    def test_closed_pocket_with_corner_radius(self):
        nodes, adj = closed_pocket(r=3.0, depth=8.0)
        (p,) = find_pockets(nodes, adj)
        self.assertEqual(p["area_cm2"], 2.0)
        self.assertEqual(p["depth_mm"], 8.0)
        self.assertEqual(p["min_corner_radius_mm"], 3.0)
        self.assertEqual(p["perimeter_mm"], 60.0)

    def test_smallest_corner_radius_wins(self):
        nodes, adj = closed_pocket(r=3.0)
        nodes.append(corner(99, r=1.5))
        adj.append((1, 99))
        self.assertEqual(find_pockets(nodes, adj)[0]["min_corner_radius_mm"], 1.5)

    def test_sharp_corners_report_no_radius(self):
        nodes, adj = closed_pocket(with_corners=False)
        (p,) = find_pockets(nodes, adj)
        self.assertIsNone(p["min_corner_radius_mm"])

    def test_pocket_open_at_one_end_is_not_closed(self):
        # one neighbour is the side face of the block below the floor level: the floor runs out the side
        nodes, adj = closed_pocket()
        nodes[4] = FaceNode(5, "plane", 80.0, (0, -1, 0), 0.0, bbox_min=(0, 0, -20), bbox_max=(20, 10, 0.0))
        self.assertEqual(find_pockets(nodes, adj), [])

    def test_shoulder_is_not_a_pocket(self):
        nodes = [floor(), wall(2, (1, 0, 0), 8.0), FaceNode(3, "plane", 100.0, (0, 1, 0), 0.0,
                                                           bbox_min=(0, 0, -20), bbox_max=(20, 10, 0.0))]
        # (the riser face 2 appears as a candidate in this tiny graph only because it has no rim neighbours)
        self.assertNotIn(1, [p["floor_face_id"] for p in find_pockets(nodes, [(1, 2), (1, 3)])])

    def test_only_the_floor_is_reported_not_the_walls_or_the_top_face(self):
        nodes, adj = closed_pocket()
        self.assertEqual([p["floor_face_id"] for p in find_pockets(nodes, adj)], [1])

    def test_hole_bottom_with_only_a_cylinder_wall_is_not_a_pocket(self):
        nodes = [floor(area=50.0), corner(2, r=4.0, depth=15.0)]
        self.assertEqual(find_pockets(nodes, [(1, 2)]), [])

    def test_shallow_recess_is_ignored(self):
        nodes, adj = closed_pocket(depth=0.5)
        self.assertEqual(find_pockets(nodes, adj), [])

    def test_tiny_floor_is_ignored(self):
        nodes, adj = closed_pocket()
        nodes[0] = floor(area=2.0)
        self.assertEqual(find_pockets(nodes, adj), [])

    def test_a_sloped_neighbour_breaks_the_pocket(self):
        nodes, adj = closed_pocket()
        nodes[1] = FaceNode(2, "plane", 100.0, (0.7071, 0.0, 0.7071), 0.0, bbox_min=(0, 0, 0), bbox_max=(20, 10, 8))
        self.assertEqual(find_pockets(nodes, adj), [])

    def test_island_corner_radius_does_not_set_the_cutter(self):
        nodes, adj = closed_pocket(r=3.0)
        nodes.append(corner(77, r=0.5, concave=False))  # a boss's outside round, not a pocket corner
        adj.append((1, 77))
        self.assertEqual(find_pockets(nodes, adj)[0]["min_corner_radius_mm"], 3.0)

    def test_floor_fillet_that_rises_is_accepted(self):
        nodes, adj = closed_pocket()
        nodes.append(FaceNode(88, "other", 30.0, bbox_min=(0, 0, 0), bbox_max=(20, 10, 2.0)))
        adj.append((1, 88))
        self.assertEqual(len(find_pockets(nodes, adj)), 1)

    def test_two_pockets_are_sorted_largest_first(self):
        n1, a1 = closed_pocket()
        n2 = [FaceNode(n.id + 100, n.kind, n.area_mm2 * (0.2 if n.id == 1 else 1.0), n.normal, n.offset, n.radius_mm,
                       n.concave, n.bbox_min, n.bbox_max, n.perimeter_mm) for n in n1]
        a2 = [(a + 100, b + 100) for a, b in a1]
        found = find_pockets(n1 + n2, a1 + a2)
        self.assertEqual([p["floor_face_id"] for p in found], [1, 101])

    def test_summary(self):
        nodes, adj = closed_pocket(with_corners=False)
        s = summarise(find_pockets(nodes, adj))
        self.assertEqual((s["count"], s["missing_corner_radius"], s["deepest_mm"]), (1, 1, 8.0))

    def test_empty_and_degenerate_inputs(self):
        self.assertEqual(find_pockets([], []), [])
        self.assertEqual(find_pockets([floor()], []), [])
        self.assertEqual(find_pockets([floor()], [(1, 1), (1, 9)]), [])


if __name__ == "__main__":
    unittest.main()
