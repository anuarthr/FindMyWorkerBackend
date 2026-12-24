"""The real model's client, with urlopen replaced, and the rules."""
import json
from unittest import mock

from django.test import SimpleTestCase

from hiring_agent.deciders import RulesModel, ToolCallingModel
from hiring_agent.tools import TOOLS
from intake.providers import ProviderError
from intake.tests.test_providers import http_error, http_response

MESSAGES = [{'role': 'system', 'content': 'sistema'}, {'role': 'user', 'content': 'Se me tapó el sanitario'}]


class ToolCallingModelTests(SimpleTestCase):

    def setUp(self):
        self.model = ToolCallingModel('https://llm.invalid/v1', 'clave-falsa', 'openai/gpt-oss-20b', 5, 'low')
        patcher = mock.patch('ai_gateway.client.urllib.request.urlopen')
        self.urlopen = patcher.start()
        self.addCleanup(patcher.stop)

    def answer(self, message):
        self.urlopen.return_value = http_response({
            'model': 'openai/gpt-oss-20b', 'choices': [{'message': message}],
            'usage': {'prompt_tokens': 700, 'completion_tokens': 40},
        })
        return self.model.reply(MESSAGES, TOOLS)

    def test_a_tool_call(self):
        function = {'name': 'buscar_trabajadores', 'arguments': '{"consulta": "sanitario tapado"}'}
        reply = self.answer({'content': None, 'tool_calls': [{'id': 'a1', 'type': 'function', 'function': function}]})
        self.assertEqual((reply.tool_calls[0].id, reply.tool_calls[0].name), ('a1', 'buscar_trabajadores'))
        self.assertEqual((reply.text, reply.prompt_tokens, reply.completion_tokens), ('', 700, 40))
        body = json.loads(self.urlopen.call_args.args[0].data)
        self.assertEqual((body['messages'], body['tools'], body['tool_choice']), (MESSAGES, TOOLS, 'auto'))
        self.assertNotIn('response_format', body)

    def test_a_text(self):
        reply = self.answer({'content': '¿Qué se dañó?'})
        self.assertEqual((reply.text, reply.tool_calls), ('¿Qué se dañó?', ()))

    def test_errors_keep_their_reason(self):
        self.urlopen.side_effect = http_error(429, '7')
        with self.assertRaises(ProviderError) as caught:
            self.model.reply(MESSAGES, TOOLS)
        self.assertEqual((caught.exception.reason, caught.exception.retry_after), ('rate_limited', 7))

    def test_a_broken_answer(self):
        with self.assertRaises(ProviderError) as caught:
            self.answer({'tool_calls': [{'id': 'a1'}]})
        self.assertEqual(caught.exception.reason, 'bad_response')


class RulesModelTests(SimpleTestCase):

    def test_a_short_text_gets_a_question(self):
        reply = RulesModel().reply([{'role': 'user', 'content': 'plomero'}], TOOLS)
        self.assertIn('?', reply.text)

    def test_the_word_lists_say_who_meets_a_quality(self):
        def worker(worker_id, *comments):
            reviews = [{'calificacion': 5, 'comentario': comment} for comment in comments]
            return {'trabajador_id': worker_id, 'total': len(reviews), 'resenas': reviews}

        workers = [worker(1, 'Muy puntual.', 'Llegó tarde.'), worker(2, 'Muy puntual.'), worker(3, 'Bien.')]
        reply = RulesModel().reply([
            {'role': 'user', 'content': 'Un plomero puntual para una fuga'},
            {'role': 'tool', 'content': json.dumps({'trabajadores': workers})},
        ], TOOLS)
        self.assertEqual(
            [(option.get('cumple'), option.get('prueba')) for option in reply.tool_calls[0].arguments['opciones']],
            [('no', 'Llegó tarde.'), ('si', 'Muy puntual.'), ('sin_datos', None)],
        )

    def test_it_hears_the_messages_one_by_one(self):
        """As the loop does. In one text, the quality could be another, and the proposal would be refused."""
        reviews = [{'calificacion': 5, 'comentario': 'Dejó todo limpio, pero llegó tarde.'}]
        workers = [{'trabajador_id': 1, 'total': 1, 'resenas': reviews}]
        reply = RulesModel().reply([
            {'role': 'user', 'content': 'Un plomero puntual para una fuga'},
            {'role': 'user', 'content': 'Mejor uno que deje limpio'},
            {'role': 'tool', 'content': json.dumps({'trabajadores': workers})},
        ], TOOLS)
        self.assertEqual(reply.tool_calls[0].arguments['opciones'][0]['cumple'], 'si')

    def test_the_draft_leaves_out_what_was_asked_about_the_options(self):
        """The worker reads it. Before any option, a question may be the job itself."""
        job, shown = '¿Me destapan el sanitario? Vivo en Gaira', {'ok': 'La persona ya ve las opciones.', 'orden': [1]}
        cases = {
            (): job,
            ('¿Cuál cobra menos por hora?', 'Mejor uno puntual'): f'{job}. Mejor uno puntual.',
            ('Perfecto, cuánto cobra el de 4.5 estrellas? También gotea la ducha.',): f'{job}. También gotea la ducha.',
        }
        for later, draft in cases.items():
            with self.subTest(later=later):
                reply = RulesModel().reply([
                    {'role': 'user', 'content': job},
                    {'role': 'tool', 'content': json.dumps(shown)},
                    *({'role': 'user', 'content': text} for text in later),
                    {'role': 'tool', 'content': json.dumps({'trabajadores': [{'trabajador_id': 1, 'resenas': []}]})},
                ], TOOLS)
                self.assertEqual(reply.tool_calls[0].arguments['descripcion'].rstrip('.'), draft.rstrip('.'))

    def test_a_draft_that_is_too_short_keeps_everything(self):
        reply = RulesModel().reply([
            {'role': 'user', 'content': 'Plomero'},
            {'role': 'tool', 'content': json.dumps({'ok': 'La persona ya ve las opciones.', 'orden': [1]})},
            {'role': 'user', 'content': '¿Cuál cobra menos?'},
            {'role': 'tool', 'content': json.dumps({'trabajadores': [{'trabajador_id': 1}]})},
        ], TOOLS)
        self.assertEqual(reply.tool_calls[0].arguments['descripcion'], 'Plomero ¿Cuál cobra menos?')

    def test_the_search_uses_the_zone_and_the_minimum_said(self):
        text = 'Se dañó un enchufe en el Rodadero, alguien de 4,5 estrellas'
        call = RulesModel().reply([{'role': 'user', 'content': text}], TOOLS).tool_calls[0]
        self.assertEqual(call.arguments, {
            'consulta': text, 'oficio': 'ELECTRICIAN', 'zona': 'el_rodadero', 'calificacion_minima': 4.5,
        })
