"""스키마에 외부 입력 형식을 중첩할 때 참조를 독립적으로 풀어 쓴다."""


def input_schema(model):
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})

    def expand(value):
        if isinstance(value, list):
            return [expand(item) for item in value]
        if isinstance(value, dict):
            if "$ref" in value:
                return expand(definitions[value["$ref"].removeprefix("#/$defs/")])
            return {key: expand(item) for key, item in value.items()}
        return value

    return expand(schema)
