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
    let xs: Vec<i64> = vec![10, 20, 30];
    let a: i64 = (xs)[(0) as usize];
    let b: i64 = (xs)[(2) as usize];
    let __result: i64 = (a).checked_add(b).expect("переполнение Int");
    assert!((__result > 0), "нарушено постусловие функции main");  // ensures
    println!("{}", __result);
}
