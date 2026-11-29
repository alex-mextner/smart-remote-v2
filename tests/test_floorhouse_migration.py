import copy
import unittest
from tools.floorhouse_migration import prepare


class MigrationTests(unittest.TestCase):
    def test_overlay_only_unknown_data_and_existing_card_identity_preserved(self):
        original = {'views':[{'cards':[{'type':'custom:floorhouse-card','id':'A','future':[1],
          'floors':[{'id':'f','rooms':[{'id':'r','custom':{'a':7}}],'objects':[
          {'type':'plant','x':2,'y':3,'w':1,'h':1,'future':'keep'}]}]}]}]}
        before=copy.deepcopy(original)
        after,scene=prepare(original,'scene:test')
        card=after['views'][0]['cards'][0]
        self.assertEqual(card.pop('scene_id'),'scene:test')
        oid=card['floors'][0]['objects'][0].pop('scene_object_id')
        self.assertEqual(after,before)
        self.assertEqual(original,before)
        self.assertEqual(scene['objects'][0]['id'],oid)
        self.assertNotIn('metric',scene['objects'][0])
        self.assertEqual(scene['schematic'][oid],{'x':2,'y':3,'width':1,'height':1})

    def test_existing_binding_and_multiple_cards_are_not_overwritten(self):
        with self.assertRaisesRegex(ValueError,'Already bound'):
            prepare({'type':'custom:floorhouse-card','scene_id':'other'})
        with self.assertRaisesRegex(ValueError,'exactly one'):
            prepare([{'type':'custom:floorhouse-card'}]*2)
