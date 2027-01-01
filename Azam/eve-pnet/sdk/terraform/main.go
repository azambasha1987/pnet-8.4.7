package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"os"

	"github.com/hashicorp/terraform-plugin-framework/providerserver"
	"terraform-provider-pnetlab/internal/provider"
)

var version = "2.1.4-8.4.7"

func main() {
	schema := flag.Bool("schema", false, "Print supported Terraform/OpenTofu resources and data sources as JSON")
	debug := flag.Bool("debug", false, "Set to true to run the provider with support for debuggers like delve")
	flag.Parse()
	if *schema {
		fmt.Println(provider.SchemaJSON())
		return
	}
	opts := providerserver.ServeOpts{
		Address: "registry.terraform.io/pnetlab/pnetlab",
		Debug:   *debug,
	}
	if err := providerserver.Serve(context.Background(), provider.New(version), opts); err != nil {
		log.SetOutput(os.Stderr)
		log.Fatal(err.Error())
	}
}
