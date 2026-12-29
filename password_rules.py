"""Rules for NEW passwords (signup, change password, reset). Logging in with an old password is never checked against these.

Refused: the most common passwords (a local list, no outside service), a password made of one repeated character or a plain run
(12345678, abcdefgh), and one that equals the person's username or email (or the part of the email before the @).
"""
import re

TOO_COMMON = "That password is too easy to guess. Please pick a less common one."
SAME_AS_ACCOUNT = "Your password can't be the same as your username or email."

# The most used passwords of 8 or more characters (shorter ones are already refused by the length rule), plus a few Pokémon favourites.
_COMMON = """
password password1 password12 password123 password1234 password12345 passw0rd p@ssw0rd p@ssword pa$$word pa55word password! password1! password2 password3
12345678 123456789 1234567890 123123123 12341234 11111111 00000000 87654321 98765432 987654321 123456789a 1234567a 12345678a 1q2w3e4r 1q2w3e4r5t
1qaz2wsx 1qazxsw2 1q2w3e4r5t6y 1qaz2wsx3edc qwertyui qwerty12 qwerty123 qwerty1234 qwertyuiop qwertyuio qwerty123456 qwertyui1 qazwsxedc qazwsx123 asdfghjk
asdfghjkl asdf1234 asdfasdf zxcvbnm1 zxcvbnm123 zxcvbnmm abcd1234 abcdefgh abcdefg1 abcdefgh1 abc12345 abc123456 abcd12345 iloveyou iloveyou1 iloveyou2
iloveyou123 ilove you1 letmein1 letmein12 letmein123 welcome1 welcome12 welcome123 welcome1234 admin123 admin1234 administrator adminadmin login123 monkey123
dragon123 dragonball master123 mustang1 superman baseball football football1 football12 baseball1 basketball soccer123 trustno1 starwars changeme changeme1
changeme123 whatever1 sunshine sunshine1 princess princess1 princess12 charlie1 michael1 jennifer jessica1 ashley12 daniel12 hunter12 freedom1 shadow12 shadow123
batman123 pokemon pokemon1 pokemon12 pokemon123 pokemon1234 pokemon! pokemons pokemontcg pokemoncards pikachu1 pikachu12 pikachu123 pikachu! pikachu pikachuu charizard
charizard1 charizard123 gengar123 eevee123 mewtwo123 ashbuynder buynder1 buynder12 buynder123 buynder1234 buyndermarket buyndermarket1 buynder2026 buynder2025
test1234 test12345 testtest testing1 testing123 tester123 qwer1234 qwe12345 qwe123456 zaq12wsx zaq1zaq1 1234qwer 1234abcd 12345qwert 123qweasd 123qwe123 1234567q
q1w2e3r4 q1w2e3r4t5 a1b2c3d4 a1234567 a12345678 aa123456 aaaa1111 aaaaaaaa aaaaaaaaa abcabc123 asd12345 asdasd123 asdfghj1 zxczxc123 passpass password01 password99
passw0rd1 secret123 secret12 mypassword mypassword1 mypass123 myspace1 letmein! iloveyou! football! monkey12 monkey1234 liverpool chocolate chocolate1 internet
computer computer1 corvette cheese123 summer12 summer2024 summer2025 summer2026 winter12 winter2024 winter2025 winter2026 spring2025 spring2026 autumn2025 autumn2026
january1 february1 december1 password2024 password2025 password2026 welcome2024 welcome2025 welcome2026 qwerty2024 qwerty2025 qwerty2026 letmein2024 letmein2025 letmein2026
iloveyou2024 iloveyou2025 iloveyou2026 123456a! a1b2c3d4e5 1a2b3c4d 1a2b3c4d5e qweasdzxc qweasdzxc123 qwertyasdfgh qwerty1! qwerty12! 11223344 11112222 12121212 12344321
13131313 14141414 15151515 20202020 21212121 22222222 33333333 44444444 55555555 66666666 77777777 88888888 99999999 123454321 12345678910 1234567891 0123456789 01234567
1234abcd! abc12345! aaaa1234 1111aaaa 1111qqqq 1q1q1q1q 1qaz1qaz 2wsx3edc 3edc4rfv 1z2x3c4v zaqxswcde qazxswedc poiuytre lkjhgfds mnbvcxz1 asdfghjkl1 qpwoeiruty
""".split()
COMMON = frozenset(w.lower() for w in _COMMON if len(w) >= 8)


def _squash(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _plain_run(p):
    """One repeated character (aaaaaaaa) or a straight run up or down (12345678, abcdefgh, 87654321)."""
    if len(set(p)) == 1:
        return True
    steps = {ord(b) - ord(a) for a, b in zip(p, p[1:])}
    return steps in ({1}, {-1}) and p.isalnum()


def problem(password, username=None, email=None):
    """-> an error message for a NEW password that is too weak, else None. username / email: the account the password is for (if known)."""
    p = (password or "").strip().lower()
    own = {x.strip().lower() for x in (username, email) if x}
    if email and "@" in email:
        own.add(email.split("@")[0].strip().lower())
    if p and (p in own or _squash(p) in {_squash(x) for x in own if x}):
        return SAME_AS_ACCOUNT
    if p in COMMON or _squash(p) in COMMON or _plain_run(p):
        return TOO_COMMON
    return None
