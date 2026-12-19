// Сгенерировано компилятором Anastasia. Не редактировать вручную.
// Эмиттер всегда скобкизует выражения полностью; предупреждения
// о redundant parentheses снимаются этой директивой.
#![allow(unused_parens)]
// В Anastasia объявление переменной требует инициализатора, поэтому
// бэкенд порождает let mut с мёртвым начальным значением, когда
// переменная сразу перезаписывается. unused_assignments снят.
#![allow(unused_assignments)]

fn main() {
    assert!(true);  // requires
    let s: String = "anastasia".to_string();
    let __result: char = (s).chars().nth((0) as usize).unwrap();
    assert!(true, "нарушено постусловие функции main");  // ensures
    println!("{}", __result);
}
