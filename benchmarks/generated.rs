// Сгенерировано компилятором Anastasia. Не редактировать вручную.
// Эмиттер всегда скобкизует выражения полностью; предупреждения
// о redundant parentheses снимаются этой директивой.
#![allow(unused_parens)]
// В Anastasia объявление переменной требует инициализатора, поэтому
// бэкенд порождает let mut с мёртвым начальным значением, когда
// переменная сразу перезаписывается. unused_assignments снят.
#![allow(unused_assignments)]

fn fact(n: i64) -> i64 {
    assert!((n >= 0));  // requires
    if (n <= 1) {
        let __result: i64 = 1;
        assert!((__result >= 1), "нарушено постусловие функции fact");  // ensures
        return __result;
    }
    let __result: i64 = (n).checked_mul(fact((n).checked_sub(1).expect("переполнение Int"))).expect("переполнение Int");
    assert!((__result >= 1), "нарушено постусловие функции fact");  // ensures
    return __result;
}

fn fib(n: i64) -> i64 {
    assert!((n >= 0));  // requires
    if (n <= 1) {
        let __result: i64 = n;
        assert!((__result >= 0), "нарушено постусловие функции fib");  // ensures
        return __result;
    }
    let a: i64 = fib((n).checked_sub(1).expect("переполнение Int"));
    let b: i64 = fib((n).checked_sub(2).expect("переполнение Int"));
    let __result: i64 = (a).checked_add(b).expect("переполнение Int");
    assert!((__result >= 0), "нарушено постусловие функции fib");  // ensures
    return __result;
}

fn gcd(a: i64, b: i64) -> i64 {
    assert!(((a >= 0) && (b >= 0)));  // requires
    if (b == 0) {
        let __result: i64 = a;
        assert!(((__result > 0) || (((a == 0) && (b == 0)))), "нарушено постусловие функции gcd");  // ensures
        return __result;
    }
    let __result: i64 = gcd(b, (a).checked_rem(b).expect("деление на ноль или переполнение Int"));
    assert!(((__result > 0) || (((a == 0) && (b == 0)))), "нарушено постусловие функции gcd");  // ensures
    return __result;
}

fn main() {
    assert!(true);  // requires
    let f: i64 = fact(10);
    let fib_val: i64 = fib(15);
    let g: i64 = gcd(1071, 462);
    let __result: i64 = ((f).checked_add(fib_val).expect("переполнение Int")).checked_add(g).expect("переполнение Int");
    assert!((__result > 0), "нарушено постусловие функции main");  // ensures
    println!("{}", __result);
}
