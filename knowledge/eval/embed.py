"""
Writes data/vectors-e5-small.json: passages and questions as vectors, with the same
multilingual-e5-small, checks and packages as users/search_eval/embed.py, plus Django
and pgvector.

    DJANGO_SETTINGS_MODULE=core.settings python -m knowledge.eval.embed <folder with the model>

Only for the evaluation: the server never loads a model.
"""
import argparse

import django

from users.search_eval.embed import FILES, REPOSITORY, REVISION, check_files, embed, load_model, load_tokenizer


def main():
    parser = argparse.ArgumentParser(description='Writes the vectors of the knowledge evaluation.')
    parser.add_argument('folder', help=f"folder with {' and '.join(FILES)}")
    folder = parser.parse_args().folder
    check_files(folder)
    django.setup()  # vectors.py reads the size of the column from the model
    from .vectors import save, texts_to_embed

    tokenizer, model = load_tokenizer(folder), load_model(folder)
    texts = texts_to_embed('e5-small')
    vectors = {item: embed(text, tokenizer, model) for item, text in texts.items()}
    path = save(
        'e5-small', vectors, texts, model=REPOSITORY, revision=REVISION, files=FILES,
        original_model='intfloat/multilingual-e5-small (MIT)',
    )
    print(f'{len(vectors)} vectors in {path}')


if __name__ == '__main__':
    main()
