import copy
import unittest
from grading_core import parse_rubric
from rubric_editor import editor_to_text, text_to_editor, import_rubric, RubricError
from examples import EXAMPLES


class RubricEditorTests(unittest.TestCase):
    def model(self):
        return {'notes':'Keep the original standards.','criteria':[{'name':'Explanation','guidance':'',
            'levels':[{'score':0,'description':'Missing.'},{'score':1.5,'description':'Partial.'},{'score':4,'description':'Complete.'}]}]}

    def test_existing_examples_round_trip_without_reinterpreting_scores(self):
        for example in EXAMPLES.values():
            before=parse_rubric(example['rubric'])
            after=parse_rubric(editor_to_text(text_to_editor(example['rubric'])))
            self.assertEqual(before,after)

    def test_nonuniform_fractional_levels_are_preserved(self):
        parsed=parse_rubric(editor_to_text(self.model()))
        self.assertEqual(parsed['criteria'][0]['allowed'],[0,1.5,4])
        self.assertEqual(parsed['criteria'][0]['max'],4)

    def test_invalid_editor_values_are_rejected(self):
        for invalid in (True,-1,float('nan'),float('inf'),'2'):
            model=self.model();model['criteria'][0]['levels'][1]['score']=invalid
            with self.subTest(invalid=invalid),self.assertRaises(RubricError):editor_to_text(model)
        model=self.model();model['criteria'][0]['levels'][1]['score']=0
        with self.assertRaises(RubricError):editor_to_text(model)
        model=self.model();model['criteria'][0]['name']='Injected\n## another | 0,1'
        with self.assertRaises(RubricError):editor_to_text(model)

    def test_ambiguous_rubrics_are_not_guessed(self):
        with self.assertRaises(RubricError):import_rubric('Excellent work deserves a high score.')
        with self.assertRaises(RubricError):import_rubric('Criterion | Excellent | Poor\nReasoning | Clear | Missing')

    def test_explicit_matrix_import_preserves_context(self):
        result=import_rubric('Accept equivalent wording.\nCriterion | Excellent (4) | Partial (2) | Missing (0)\nReasoning | Clear | Partial | Missing')
        self.assertEqual(result['editor']['notes'],'Accept equivalent wording.')
        parsed=parse_rubric(editor_to_text(result['editor']))
        self.assertEqual(parsed['criteria'][0]['allowed'],[0,2,4])
        self.assertIn('4: Clear',parsed['criteria'][0]['description'])

    def test_long_table_import(self):
        result=import_rubric('Criterion\tPoints\tDescription\nEvidence\t2\tRelevant\nEvidence\t0\tMissing')
        self.assertEqual(len(result['editor']['criteria']),1)
        self.assertEqual(parse_rubric(editor_to_text(result['editor']))['criteria'][0]['allowed'],[0,2])

    def test_missing_scoring_guidance_blocks_publication(self):
        model=self.model();model['criteria'][0]['levels'][1]['description']=''
        with self.assertRaises(RubricError):editor_to_text(model)
        model['criteria'][0]['guidance']='Award partial credit according to the documented examples.'
        self.assertTrue(editor_to_text(model))


if __name__=='__main__':unittest.main(verbosity=2)
