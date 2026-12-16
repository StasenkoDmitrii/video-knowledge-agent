BEGIN;

INSERT INTO groups (name)
VALUES ('демо-01')
ON CONFLICT (name) DO NOTHING;

INSERT INTO subjects (group_id, name)
SELECT g.id, s.name
FROM groups g
CROSS JOIN (
    VALUES
        ('Математический анализ'),
        ('Линейная алгебра'),
        ('Программирование на Python'),
        ('Базы данных')
) AS s(name)
WHERE g.name = 'демо-01'
ON CONFLICT (group_id, name) DO NOTHING;

INSERT INTO faq (question, answer)
SELECT v.question, v.answer
FROM (
    VALUES
        ('Как получить права старосты?', 'Нажмите в главном меню кнопку «Запросить права старосты» и отправьте ваши ФИО и номер группы. Администратор рассмотрит заявку.'),
        ('Как задать вопрос по лекции?', 'Выберите нужный предмет в меню «Выбор предмета» и нажмите кнопку «Задать вопрос по материалам».')
) AS v(question, answer)
WHERE NOT EXISTS (
    SELECT 1 FROM faq f WHERE f.question = v.question
);

COMMIT;
