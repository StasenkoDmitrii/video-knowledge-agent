```mermaid
flowchart TD
    subgraph BOT[Телеграм-бот]
        START["/start<br/>Приветственное сообщение"]
        GROUP["Ввод учебной группы"]
        DB_GROUP["Обращение к базе данных<br/>Поиск группы по введённому значению"]
        START --> GROUP --> DB_GROUP

        subgraph MENU[Главное меню]
            FAQ["FAQ<br/>Ответы на частые вопросы<br/>(+ возможно возможность задавать новые вопросы)"]
            SUBJECT["Выбор предмета<br/>Переход в меню выбора предмета"]
            REQUEST["Запросить права старосты"]
        end
        DB_GROUP --> MENU

        subgraph APPLICATION[Заявка на права старосты]
            NAME["Пользователь вводит свои ФИО и группу"]
        end
        REQUEST --> APPLICATION
        APPLICATION --> MODERATION["Заявка отправляется на модерацию к администратору бота"]

        FAQ --> DB_FAQ["Обращение к базе данных<br/>Получение всех вопросов и ответов"]
        SUBJECT --> DB_SUBJECT["Обращение к базе данных<br/>Поиск существующих в группе предметов"]

        subgraph SUBJECTS[Выбор предмета]
            PYTHON["Введение в программирование на Python"]
            ALGORITHMS["Алгоритмы и структуры данных"]
            DATABASES["Базы данных"]
            OTHER["..."]
        end
        DB_SUBJECT --> SUBJECTS

        subgraph ACTIONS[Действия]
            REGULATION["Регламент<br/>Домашние задания, даты их сдачи и требования"]
            QUESTION["Задать вопрос по материалам<br/>(пользователь пишет вопрос свободным текстом)"]
            ADD_VIDEO["Добавить видео"]
            subgraph MATERIALS[ ]
                LECTURES["Лекции<br/>Доступ к видеозаписям лекций (практик) группы"]
                NOTES["Конспекты<br/>Доступ к конспектам лекций (практик) группы"]
            end
        end
        SUBJECTS --> ACTIONS

        QUESTION --> DB_SEARCH["Обращение к базе данных<br/>Поиск фрагментов лекций предмета, близких по смыслу"]
        DB_SEARCH --> GENERATE["Генерация ответа по найденным фрагментам"]

        MATERIALS --> DB_DATES["Обращение к базе данных<br/>Получение дат (тем) для существующих конспектов/лекций"]
        DB_DATES --> DATE["Выбор даты<br/>Выбор из существующих в базе данных лекций/конспектов по дате (теме)"]

        REGULATION --> DB_HOMEWORK["Обращение к базе данных<br/>Получение информации об известных домашних заданиях"]

        RESPONSE["Отправка ответа пользователю<br/>(файл, текст, ответ со ссылками на лекции (дата, таймкод))"]
        DB_FAQ --> RESPONSE
        GENERATE --> RESPONSE
        DATE --> RESPONSE
        DB_HOMEWORK --> RESPONSE

        ADD_VIDEO -->|Проверка наличия прав старосты или администратора| UPLOAD["Загрузка видео в бота"]
        UPLOAD --> SAVE_VIDEO["Сохранение видео, передача его в ML-агента"]
        SAVE_NOTES["Сохранение конспекта и фрагментов расшифровки с таймкодами"]
    end

    subgraph AI[ИИ-агент]
        FILTER["Проверка видео на соответствие (фильтр на спам)"]
        TRANSCRIBE["Транскрибация полученного видео"]
        EMBEDDINGS["Разбиение расшифровки на фрагменты и вычисление эмбеддингов"]
        SUMMARY["Создание конспекта"]
        FILTER --> TRANSCRIBE --> EMBEDDINGS --> SUMMARY
    end

    SAVE_VIDEO --> AI
    AI --> SAVE_NOTES

    %% Справа от ИИ-агента на исходном скриншоте видны ещё две стрелки (входящая и исходящая), но их конечные блоки обрезаны.

    classDef bot fill:#A1C4FD,stroke:none,color:#333;
    classDef database fill:#FFA08F,stroke:none,color:#333;
    classDef ml fill:#82C9A3,stroke:none,color:#333;
    class START,GROUP,FAQ,SUBJECT,REQUEST,NAME,MODERATION,PYTHON,ALGORITHMS,DATABASES,OTHER,REGULATION,QUESTION,ADD_VIDEO,LECTURES,NOTES,DATE,RESPONSE,UPLOAD bot;
    class DB_GROUP,DB_FAQ,DB_SUBJECT,DB_SEARCH,DB_DATES,DB_HOMEWORK,SAVE_VIDEO,SAVE_NOTES database;
    class GENERATE,FILTER,TRANSCRIBE,EMBEDDINGS,SUMMARY ml;
```
