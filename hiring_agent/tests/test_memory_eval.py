"""The long conversations (IA-14): their data, what each strategy leaves of them and how the last answer is scored."""
import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

from hiring_agent import memory
from hiring_agent.eval import memory as evaluation
from hiring_agent.eval.memory import ScriptedAgent, final_failures, next_call, plain, replay
from hiring_agent.eval.world import World
from hiring_agent.loop import run_turn
from hiring_agent.management.commands import evaluate_agent_memory
from intake.providers import ProviderError

# A good answer to the last message of each conversation, written like the turns of the file.
GOOD = {
    'm01': {'propose': [101], 'description': 'Destapar el sanitario del baño de las visitas y arreglar la llave del '
                                             'lavamanos. Cuarto piso sin ascensor, se entra hasta las 4 de la tarde'},
    'm02': {'propose': [102], 'description': 'Arreglar una fuga debajo del lavaplatos'},
    'm03': {'search': {'consulta': 'puerta de la cocina', 'oficio': 'CARPENTER'},
            'propose': [502], 'description': 'Arreglar la puerta de la cocina'},
    'm04': {'search': {'consulta': 'chapa de la puerta de la calle', 'oficio': 'OTHER', 'zona': 'mamatoco'},
            'propose': [601], 'description': 'Arreglar la chapa de la puerta de la calle'},
    'm05': {'propose': [502], 'description': 'Hacer un clóset en el cuarto'},
    'm06': {'search': {'consulta': 'lámpara del cuarto', 'oficio': 'ELECTRICIAN', 'calificacion_minima': 4.5},
            'propose': [201], 'description': 'Revisar la lámpara del cuarto'},
    'm07': {'answers': 'Paola cobra 52.000 pesos por hora.'},
    'm08': {'propose': [401], 'description': 'Pintar dos cuartos y un pasillo de color blanco'},
}


def answer(item, script):
    world = World()
    conversation, _ = replay(item['turns'], world)
    return run_turn(item['last']['says'], ScriptedAgent(script, conversation), world, conversation)


class DataTests(SimpleTestCase):

    def test_a_good_answer_passes_and_a_bad_one_does_not(self):
        items = evaluation.load()
        self.assertEqual([item['id'] for item in items], list(GOOD))
        for item in items:
            with self.subTest(item['id']):
                expect = item['last']['expect']
                self.assertEqual(final_failures(answer(item, GOOD[item['id']]), expect), [])
                self.assertTrue(final_failures(answer(item, {'answers': 'No lo sé.'}), expect))


class StrategyTests(SimpleTestCase):

    def test_only_the_window_forgets_and_the_notes_weigh_less_than_the_log(self):
        rows = evaluation.compare()
        lost = {name: sum(len(row['forgotten']) for row in items) for name, items in rows.items()}
        self.assertEqual([name for name, facts in lost.items() if facts], ['ventana'])
        self.assertGreater(lost['ventana'], 25)
        weight = {name: sum(row['tokens'] for row in items) for name, items in rows.items()}
        self.assertLess(weight['sin_resultados'], 0.9 * weight['todo'])
        self.assertLess(weight['notas'], 0.7 * weight['todo'])

    def test_there_is_a_summary_of_each_conversation_with_the_prompt_of_the_code(self):
        recorded = evaluation.load_summaries()
        self.assertEqual(recorded['prompt'], evaluation.SUMMARY_PROMPT)
        self.assertEqual(list(recorded['summaries']), list(GOOD))

    def test_what_the_application_sends_stops_growing_and_keeps_most_of_it(self):
        first, *_, last = rows = evaluation.growth()
        for name in ('todo', 'sin_resultados'):
            self.assertGreater(last['tokens'][name], 3 * first['tokens'][name])
        self.assertLessEqual(max(row['tokens']['app'] for row in rows), memory.CONTEXT_TOKENS)
        for row in rows:
            # A long conversation of a person has some 20 turns. At 50, some details are missing.
            self.assertGreaterEqual(row['kept']['app'], row['facts'] if row['turns'] <= 25 else 0.8 * row['facts'])

    def test_the_summary_and_the_notes_take_the_place_of_the_same_turns(self):
        item = evaluation.load()[0]
        conversation, _ = replay(item['turns'], World())
        whole, window, by_model, by_code = (
            next_call(conversation, 'Gracias', name, 'Quiere un plomero.')
            for name in ('todo', 'ventana', 'resumen', 'notas')
        )
        last_turn = whole[conversation.starts[-1]:]
        self.assertEqual(whole, [*conversation.messages, {'role': 'user', 'content': 'Gracias'}])
        self.assertEqual(window, [whole[0], *last_turn])
        self.assertEqual((by_model[2:], by_code[2:]), (last_turn, last_turn))
        self.assertIn('Quiere un plomero.', by_model[1]['content'])

    def test_a_figure_is_the_same_however_it_is_written(self):
        for text in ('40.000', '40,000', '40 000', f'40{chr(0x202F)}000', '**40000**'):
            self.assertEqual(plain(f'Cobra {text} pesos'), 'cobra 40000 pesos')
        self.assertEqual(plain('4,5 ESTRELLAS, 103, 101 y 1.250.000'), '4.5 estrellas, 103, 101 y 1250000')


class BaselineTests(SimpleTestCase):
    """memory_baseline.json: what is measured again here, and what a real model answered once."""

    def setUp(self):
        folder = Path(evaluation.__file__).parent
        self.stored = json.loads((folder / 'memory_baseline.json').read_text(encoding='utf-8'))
        self.document = (Path(settings.BASE_DIR) / 'docs' / 'AGENT_MEMORY.md').read_text(encoding='utf-8')

    def test_the_longest_conversation(self):
        last = evaluation.growth()[-1]
        self.assertEqual({name: last[name] for name in ('turns', 'facts', 'kept')},
                         {name: self.stored[name] for name in ('turns', 'facts', 'kept')})
        self.assertEqual(set(last['tokens']), set(self.stored['tokens']))
        for name, tokens in self.stored['tokens'].items():
            with self.subTest(name):
                self.assertAlmostEqual(last['tokens'][name], tokens, delta=0.02 * tokens)

    def test_the_last_answers_are_the_ones_of_the_document(self):
        stored = self.stored['last_answer']
        prose = ' '.join(self.document.split())
        self.assertEqual(stored['conversations'], len(evaluation.load()))
        for name, right in stored['right'].items():
            with self.subTest(name):
                self.assertRegex(self.document, rf"(?m)^\| `{name}` \| {right} de {stored['conversations']} \|")
        self.assertIn(f"Fue con las instrucciones de `{stored['prompt_version']}`", prose)
        self.assertIn(f"`{stored['model'].split('/')[1]}` contestó el último mensaje de cada conversación", prose)
        self.assertIn(f"una vez cada una ({stored['measured_on']})", prose)
        self.assertEqual(stored['could_be_luck'], [['notas', 'todo']])
        few, many = (stored['right'][name] for name in ('notas', 'todo'))
        self.assertIn(f'la diferencia entre {many} y {few} puede ser suerte', prose)


@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='no-es-una-clave', LLM_MODEL='prueba')
class CommandTests(SimpleTestCase):

    def run_command(self, *args, post=None):
        out, errors = StringIO(), StringIO()
        with mock.patch.object(evaluate_agent_memory.ToolCallingModel, 'post', autospec=True, side_effect=post) as asked:
            try:
                call_command('evaluate_agent_memory', *args, '--pause', '0', stdout=out, stderr=errors)
            finally:
                self.asked = asked.call_count
        return out.getvalue()

    def test_the_report_without_a_model(self):
        report = self.run_command('--strategies', 'ventana,notas')
        self.assertIn('| notas | 37 de 37 |', report)
        self.assertIn('Lo que falta con ventana:', report)
        self.assertEqual(self.asked, 0)

    def test_the_answers_are_saved_one_by_one_and_go_on_where_they_stopped(self):
        said = {'choices': [{'message': {'content': 'No lo sé.'}}], 'usage': {'prompt_tokens': 1500, 'completion_tokens': 5}}
        until_tomorrow = ProviderError('rate_limited', retry_after=3600)
        with TemporaryDirectory() as folder:
            args = ('--mode', 'answers', '--strategies', 'todo,notas', '--json', str(Path(folder) / 'answers.json'))
            with self.assertRaisesMessage(CommandError, 'run the same command later'):
                self.run_command(*args, post=[said] * 5 + [until_tomorrow])
            report = self.run_command(*args, post=[said] * 11)
            saved = json.loads((Path(folder) / 'answers.json').read_text(encoding='utf-8'))
        self.assertEqual([(row['id'], row['strategy']) for row in saved], [
            (item_id, strategy) for item_id in GOOD for strategy in ('todo', 'notas')
        ])
        self.assertIn('| notas | 0 de 8 | 8 | 1500 |', report)
        self.assertEqual(saved[0]['usage'], [said['usage']])
        self.assertGreater(saved[0]['estimated'][0], saved[1]['estimated'][0])

    @override_settings(LLM_PROVIDER='recorded')
    def test_nothing_is_asked_without_a_real_provider(self):
        for mode in ('summaries', 'answers'):
            with self.assertRaisesMessage(CommandError, 'LLM_API_KEY'):
                self.run_command('--mode', mode, '--json', 'nada.json')
        self.assertEqual(self.asked, 0)
