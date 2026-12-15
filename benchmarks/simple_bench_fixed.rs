fn fact(n: i64) -> i64 {
    if n <= 1 { 1 } else { n * fact(n - 1) }
}

fn fib(n: i64) -> i64 {
    if n <= 1 { n } else { fib(n - 1) + fib(n - 2) }
}

fn gcd(a: i64, b: i64) -> i64 {
    if b == 0 { a } else { gcd(b, a % b) }
}

fn compute() -> i64 {
    let f = fact(10);
    let fib_val = fib(15);
    let g = gcd(1071, 462);
    f + fib_val + g
}

fn main() {
    println!("{}", compute());
}