import unittest
from math import pi,dist
from kinematics import fk,ik,plan

class KinematicsTests(unittest.TestCase):
    def test_round_trip(self):
        q=[.2,.9,-1.2,-.7]
        p=fk(q)[-1]
        self.assertTrue(any(dist(fk(s)[-1],p)<1e-9 for s in ik(*p,pitch=sum(q[1:]))))
    def test_unreachable(self):
        with self.assertRaises(ValueError): ik(2.,0.,.1)
    def test_invalid(self):
        with self.assertRaises(ValueError): ik(float("nan"),0.,.1)
    def test_outside_plate(self):
        plate=dict(xmin=.12,xmax=.30,ymin=-.12,ymax=.12,z=0.)
        with self.assertRaises(ValueError): plan([.22,0,.025],[.5,0,.025],plate)
if __name__=="__main__": unittest.main()
