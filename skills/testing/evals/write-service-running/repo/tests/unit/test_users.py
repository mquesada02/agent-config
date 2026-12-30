import unittest

from app.users import UserStore


class UserStoreTest(unittest.TestCase):
    def test_the_first_id_is_one(self):
        self.assertEqual(UserStore().create("Ada")["id"], 1)
