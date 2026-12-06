"""Source-level guards for the retired automatic publication path."""
import ast
from pathlib import Path
import unittest

class LegacyPublicationGuardTests(unittest.TestCase):
    def test_upload_and_download_fail_closed(self):
        tree=ast.parse((Path(__file__).resolve().parents[1]/"release_manager"/"web.py").read_text())
        for name in ("upload","download"):
            matches=[n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==name]
            self.assertEqual(len(matches),1)
            node=matches[0]
            self.assertEqual(len(node.body),1)
            self.assertIsInstance(node.body[0],ast.Raise)
            self.assertEqual(node.body[0].exc.args[0].value,503)

    def test_preview_does_not_offer_download(self):
        tree=ast.parse((Path(__file__).resolve().parents[1]/"release_manager"/"web.py").read_text())
        node=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=="preview")
        assigns=[n for n in ast.walk(node) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="download" for t in n.targets)]
        self.assertEqual(len(assigns),1)
        self.assertIsNone(assigns[0].value.value)

if __name__=="__main__":
    unittest.main()
