// Сгенерировано компилятором Anastasia. Не редактировать вручную.
// Эмиттер всегда скобкизует выражения полностью; предупреждения
// о redundant parentheses снимаются этой директивой.
#![allow(unused_parens)]
// В Anastasia объявление переменной требует инициализатора, поэтому
// бэкенд порождает let mut с мёртвым начальным значением, когда
// переменная сразу перезаписывается. unused_assignments снят.
#![allow(unused_assignments)]

fn add(a: i64, b: i64) -> i64 {
    assert!(true);  // requires
    let __result: i64 = (a).checked_add(b).expect("переполнение Int");
    assert!((__result == (a).checked_add(b).expect("переполнение Int")), "нарушено постусловие функции add");  // ensures
    return __result;
}

fn fact(n: i64) -> i64 {
    assert!((n >= 0));  // requires
    let mut acc: i64 = 1;
    let mut i: i64 = 1;
    // invariant: ((i >= 1) && (acc >= 1))
    while (i <= n) {
        acc = (acc).checked_mul(i).expect("переполнение Int");
        i = (i).checked_add(1).expect("переполнение Int");
    }
    let __result: i64 = acc;
    assert!((__result >= 1), "нарушено постусловие функции fact");  // ensures
    return __result;
}

fn main() {
    assert!(true);  // requires
    let x: i64 = add(3, 4);
    let f: i64 = fact(5);
    let __result: i64 = (x).checked_add(f).expect("переполнение Int");
    assert!((__result > 0), "нарушено постусловие функции main");  // ensures
    println!("{}", __result);
}
