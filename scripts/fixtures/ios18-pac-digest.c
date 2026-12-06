/* The standalone object bundle has no fileset loader. Resolve the data and authenticated
 * function relocations for its real XNU SHA-256 implementation. */
#include <corecrypto/ccsha2_internal.h>
#include <corecrypto/ccdigest_internal.h>

void fixture_bind_digest(struct ccdigest_info *di);
void
fixture_bind_digest(struct ccdigest_info *di)
{
	di->initial_state = ccsha256_initial_state;
	di->compress = ccsha256_ltc_compress;
	di->final = ccdigest_final_64be;
}
