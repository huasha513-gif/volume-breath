import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import vb_audit as A
import core as C


class OutboxPremise(unittest.TestCase):
    def test_note_dropped_when_premise_gone_before_delivery(self):
        said, ev = [], []
        replied = {"v": False}
        box = A.Outbox(say=lambda t: said.append(t) or True, now=lambda: 100.0)
        box.put("对方没回, 你可以自己放行", still_valid=lambda: not replied["v"], on_sent=lambda: ev.append("sent"),
                on_drop=lambda: ev.append("drop"))
        replied["v"] = True
        box.flush()
        self.assertEqual(said, [])
        self.assertEqual(ev, ["drop"])

    def test_on_sent_only_after_real_delivery(self):
        ok = {"v": False}
        said, ev = [], []
        box = A.Outbox(say=lambda t: (said.append(t) or True) if ok["v"] else False, now=lambda: 100.0)
        box.put("找人纸条", retry_s=0.0, still_valid=lambda: True, on_sent=lambda: ev.append("sent"))
        box.flush()
        self.assertEqual(ev, [])
        ok["v"] = True
        box.flush()
        self.assertEqual(ev, ["sent"])


class OutboxPremiseError(unittest.TestCase):
    def test_premise_check_error_means_no_delivery_and_drop(self):
        said, ev = [], []
        box = A.Outbox(say=lambda t: said.append(t) or True, now=lambda: 100.0)

        def boom():
            raise RuntimeError("x")
        box.put("对方没回, 你可以自己放行", still_valid=boom, on_sent=lambda: ev.append("sent"), on_drop=lambda: ev.append("drop"))
        box.flush()
        self.assertEqual(said, [])
        self.assertEqual(ev, ["drop"])
        self.assertFalse(box.items)


class DoneWords(unittest.TestCase):
    def test_received_material_is_not_done(self):
        self.assertIsNone(C.ITEM_DONE_RE.search("已收到材料，准备实施"))

    def test_closed_loop_and_kept_for_reference_are_done(self):
        self.assertIsNotNone(C.ITEM_DONE_RE.search("已闭环的单（列着备查）"))


if __name__ == "__main__":
    unittest.main()
