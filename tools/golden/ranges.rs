// Сгенерировано компилятором Anastasia. Не редактировать вручную.
// Эмиттер всегда скобкизует выражения полностью; предупреждения
// о redundant parentheses снимаются этой директивой.
#![allow(unused_parens)]
// В Anastasia объявление переменной требует инициализатора, поэтому
// бэкенд порождает let mut с мёртвым начальным значением, когда
// переменная сразу перезаписывается. unused_assignments снят.
#![allow(unused_assignments)]

fn sum_range(from: i64, to: i64) -> i64 {
    assert!(true);  // requires
    let mut acc: i64 = 0;
    for i in (from..=to) {
        acc = (acc + i);
    }
    let __result: i64 = acc;
    assert!((__result >= 0), "нарушено постусловие функции sum_range");  // ensures
    return __result;
}

fn empty_sum() -> i64 {
    assert!(true);  // requires
    let mut acc: i64 = 0;
    for i in (5..=1) {
        acc = (acc + i);
    }
    let __result: i64 = acc;
    assert!((__result == 0), "нарушено постусловие функции empty_sum");  // ensures
    return __result;
}

fn count_even(from: i64, to: i64) -> i64 {
    assert!(true);  // requires
    let mut i: i64 = from;
    let mut count: i64 = 0;
    // invariant: (i >= from)
    while (i <= to) {
        if ((i).checked_rem(2).expect("деление на ноль или переполнение Int") == 0) {
            count = (count).checked_add(1).expect("переполнение Int");
        }
        i = (i).checked_add(1).expect("переполнение Int");
    }
    let __result: i64 = count;
    assert!((__result >= 0), "нарушено постусловие функции count_even");  // ensures
    return __result;
}

fn main() {
    assert!(true);  // requires
    let s: i64 = sum_range(1, 10);
    let e: i64 = empty_sum();
    let c: i64 = count_even(1, 10);
    let __result: i64 = ((s).checked_add(e).expect("переполнение Int")).checked_add(c).expect("переполнение Int");
    assert!((__result > 0), "нарушено постусловие функции main");  // ensures
    println!("{}", __result);
}
