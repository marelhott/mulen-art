import ast
import pathlib
import unittest

from app_runtime import breeder, core


def payload(**extra):
    return {"generation_type": "breeder", "image_base64": "x", **extra}


class BreederInput(unittest.TestCase):
    def test_defaults_need_no_checkpoint(self):
        parsed = core.parse_input(payload())
        self.assertEqual((parsed.model_id, parsed.lora_id, parsed.breeder_class, parsed.breeder_chaos), ("icgan_breeder", "none", -1, 0.7))

    def test_category_and_chaos_are_validated(self):
        self.assertEqual(core.parse_input(payload(breeder_class=980, breeder_chaos=9)).breeder_chaos, 1.0)
        self.assertEqual(core.parse_input(payload(breeder_class=0, breeder_chaos=0)).breeder_chaos, 0.2)
        for bad in (1000, -2, "980", True, 1.5):
            with self.assertRaises(ValueError, msg=repr(bad)):
                core.parse_input(payload(breeder_class=bad))

    def test_needs_an_input_picture(self):
        with self.assertRaises(ValueError):
            core.parse_input({"generation_type": "breeder"})

    def test_other_types_keep_their_defaults(self):
        parsed = core.parse_input({"image_base64": "x", "breeder_class": 5000})
        self.assertEqual(parsed.breeder_class, -1)


class BreederDeployment(unittest.TestCase):
    source = (pathlib.Path(__file__).parents[1] / "modal_app.py").read_text()

    def function(self, name):
        node = next(n for n in ast.parse(self.source).body if isinstance(n, ast.FunctionDef) and n.name == name)
        return ast.get_source_segment(self.source, node)

    def test_routed_to_the_cpu_function_without_gpu_cost(self):
        self.assertIn("breeder_job.spawn", self.function("spawn_job"))
        self.assertIn('not in {"vari", "collage", "breeder"}', self.function("generate_job"))

    def test_image_fetches_the_commit_the_module_names(self):
        self.assertIn(f'IC_GAN_COMMIT = "{breeder.IC_GAN_COMMIT}"', self.source)


if __name__ == "__main__":
    unittest.main()
