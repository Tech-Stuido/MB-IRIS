import unittest
import numpy as np
import cv2
from mapping import world_points,solve_pose
from vision import pixel_to_world

class MappingTests(unittest.TestCase):
    def test_synthetic_overhead(self):
        board=np.array([[x*.035,y*.035,0] for x in range(1,7) for y in range(1,5)])
        pts=world_points(board,[85,-100],90,0)
        K=np.array([[800.,0,320],[0,800,240],[0,0,1]])
        dist=np.zeros(5)
        r=np.array([np.pi,0.,0.])
        t=np.array([0.,0.,.7])
        pixels,_=cv2.projectPoints(pts,r,t,K,dist)
        R,T,e=solve_pose(pts,pixels,K,dist)
        self.assertLess(e,1e-5)
        u,v=pixels.reshape(-1,2)[0]
        np.testing.assert_allclose(pixel_to_world(u,v,0,K,dist,R,T),pts[0],atol=1e-6)
    def test_insufficient_corners(self):
        with self.assertRaises(ValueError):
            solve_pose(np.zeros((4,3)),np.zeros((4,2)),np.eye(3),np.zeros(5))
    def test_origin_and_rotation(self):
        np.testing.assert_allclose(world_points([[.035,0,0]],[100,20],90,0),[[.1,.055,0]],atol=1e-9)
