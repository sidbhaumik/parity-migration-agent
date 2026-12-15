# Triage: wwi\_oltp

135 procedures. No model calls.

| Verdict | Procedures | Share |
|---|---|---|
| in scope | 59 | 44% |
| random | 25 | 19% |
| result\_set | 20 | 15% |
| calls\_procedure | 17 | 13% |
| dynamic\_sql | 13 | 10% |
| no\_outputs | 1 | 1% |

Procedures breaking each rule (one procedure may break several):

- random: 29
- calls\_procedure: 20
- dynamic\_sql: 14
- ddl: 2

The verdict is the first rule broken, in source order.

| Procedure | Lines | Verdict | Constructs | Advisory |
|---|---|---|---|---|
| DataLoadSimulation.AddSpecialDeals | 38 | in scope |  |  |
| DataLoadSimulation.AddStockItems | 73 | in scope |  |  |
| WebApi.DeleteBuyingGroup | 5 | in scope |  |  |
| WebApi.DeleteCity | 5 | in scope |  |  |
| WebApi.DeleteColor | 5 | in scope |  |  |
| WebApi.DeleteCountry | 5 | in scope |  |  |
| WebApi.DeleteCustomer | 5 | in scope |  |  |
| WebApi.DeleteCustomerCategory | 5 | in scope |  |  |
| WebApi.DeleteDeliveryMethod | 5 | in scope |  |  |
| WebApi.DeletePackageType | 5 | in scope |  |  |
| WebApi.DeletePaymentMethod | 5 | in scope |  |  |
| WebApi.DeleteStateProvince | 5 | in scope |  |  |
| WebApi.DeleteStockGroup | 5 | in scope |  |  |
| WebApi.DeleteStockItem | 5 | in scope |  |  |
| WebApi.DeleteSupplier | 5 | in scope |  |  |
| WebApi.DeleteSupplierCategory | 5 | in scope |  |  |
| WebApi.DeleteTransactionType | 5 | in scope |  |  |
| WebApi.InsertBuyingGroupsFromJson | 8 | in scope | json | result\_set |
| WebApi.InsertCitiesFromJson | 11 | in scope | json | result\_set |
| WebApi.InsertColorsFromJson | 8 | in scope | json | result\_set |
| WebApi.InsertCountriesFromJson | 17 | in scope | json | result\_set |
| WebApi.InsertCustomerCategoriesFromJson | 8 | in scope | json | result\_set |
| WebApi.InsertCustomersFromJson | 34 | in scope | json | result\_set |
| WebApi.InsertDeliveryMethodsFromJson | 8 | in scope | json | result\_set |
| WebApi.InsertPackageTypesFromJson | 8 | in scope | json | result\_set |
| WebApi.InsertPaymentMethodsFromJson | 8 | in scope | json | result\_set |
| WebApi.InsertStateProvincesFromJson | 13 | in scope | json | result\_set |
| WebApi.InsertStockGroupsFromJson | 8 | in scope | json | result\_set |
| WebApi.InsertStockItemsFromJson | 27 | in scope | json | result\_set |
| WebApi.InsertSupplierCategoriesFromJson | 8 | in scope | json | result\_set |
| WebApi.InsertSuppliersFromJson | 32 | in scope | json | result\_set |
| WebApi.InsertTransactionTypesFromJson | 8 | in scope | json | result\_set |
| WebApi.UpdateBuyingGroupFromJson | 10 | in scope | json |  |
| WebApi.UpdateCityFromJson | 15 | in scope | json |  |
| WebApi.UpdateColorFromJson | 10 | in scope | json |  |
| WebApi.UpdateCountryFromJson | 26 | in scope | json |  |
| WebApi.UpdateCustomerCategoryFromJson | 10 | in scope | json |  |
| WebApi.UpdateCustomerFromJson | 61 | in scope | json |  |
| WebApi.UpdateCustomerTransactionFromJson | 26 | in scope | json |  |
| WebApi.UpdateDeliveryMethodFromJson | 10 | in scope | json |  |
| WebApi.UpdateInvoiceFromJson | 37 | in scope | json |  |
| WebApi.UpdatePackageTypeFromJson | 10 | in scope | json |  |
| WebApi.UpdatePaymentMethodFromJson | 10 | in scope | json |  |
| WebApi.UpdatePurchaseOrderFromJson | 21 | in scope | json |  |
| WebApi.UpdateSalesOrderFromJson | 26 | in scope | json |  |
| WebApi.UpdateSpecialDealFromJson | 30 | in scope | json |  |
| WebApi.UpdateStateProvinceFromJson | 19 | in scope | json |  |
| WebApi.UpdateStockGroupFromJson | 10 | in scope | json |  |
| WebApi.UpdateStockItemFromJson | 48 | in scope | json |  |
| WebApi.UpdateSupplierCategoryFromJson | 10 | in scope | json |  |
| WebApi.UpdateSupplierFromJson | 57 | in scope | json |  |
| WebApi.UpdateSupplierTransactionFromJson | 31 | in scope | json |  |
| WebApi.UpdateTransactionTypeFromJson | 10 | in scope | json |  |
| Website.ActivateWebsiteLogon | 25 | in scope | rowcount |  |
| Website.ChangePassword | 24 | in scope | rowcount |  |
| Website.InsertCustomerOrders | 63 | in scope | table\_parameter, try\_catch | clock |
| Website.InvoiceCustomerOrders | 153 | in scope | json, table\_parameter, table\_variable, try\_catch | clock |
| Website.RecordColdRoomTemperatures | 49 | in scope | rowcount, table\_parameter, try\_catch, while\_loop |  |
| Website.RecordVehicleTemperature | 57 | in scope | json, rowcount, try\_catch |  |
| Application.Configuration\_ConfigureForEnterpriseEdition | 11 | calls\_procedure | calls\_procedure |  |
| Application.Configuration\_PrepareForAzureStandard | 9 | calls\_procedure | calls\_procedure |  |
| DataLoadSimulation.CreateCustomerOrders | 112 | calls\_procedure | calls\_procedure, random, while\_loop | top\_order\_by |
| DataLoadSimulation.DeactivateTemporalTablesBeforeDataLoad | 702 | calls\_procedure | calls\_procedure, ddl, dynamic\_sql |  |
| DataLoadSimulation.GetRandomBuyingGroupNotInUse | 84 | calls\_procedure | calls\_procedure, while\_loop |  |
| DataLoadSimulation.InvoicePickedOrders | 204 | calls\_procedure | calls\_procedure, cursor, fetch\_status, json, while\_loop |  |
| DataLoadSimulation.PerformStocktake | 65 | calls\_procedure | calls\_procedure, random, while\_loop |  |
| DataLoadSimulation.PickStockForCustomerOrders | 118 | calls\_procedure | calls\_procedure, cursor, fetch\_status, merge, table\_variable, while\_loop |  |
| DataLoadSimulation.PlaceSupplierOrders | 128 | calls\_procedure | calls\_procedure, table\_variable |  |
| DataLoadSimulation.PopulateDataTo180DaysAgo | 23 | calls\_procedure | calls\_procedure | clock |
| DataLoadSimulation.PopulateDataToCurrentDate | 23 | calls\_procedure | calls\_procedure | clock |
| DataLoadSimulation.PopulateOneDayOfHistory | 22 | calls\_procedure | calls\_procedure |  |
| DataLoadSimulation.ProcessCustomerPayments | 61 | calls\_procedure | calls\_procedure, table\_variable |  |
| DataLoadSimulation.ReactivateTemporalTablesAfterDataLoad | 77 | calls\_procedure | calls\_procedure, ddl |  |
| DataLoadSimulation.RecordColdRoomTemperatures | 72 | calls\_procedure | calls\_procedure, random, while\_loop |  |
| DataLoadSimulation.RecordInvoiceDeliveries | 92 | calls\_procedure | calls\_procedure, cursor, fetch\_status, json, random, while\_loop |  |
| Sequences.ReseedAllSequences | 33 | calls\_procedure | calls\_procedure |  |
| Application.AddRoleMemberIfNonexistent | 33 | dynamic\_sql | dynamic\_sql, try\_catch |  |
| Application.Configuration\_ApplyAuditing | 75 | dynamic\_sql | dynamic\_sql, try\_catch |  |
| Application.Configuration\_ApplyColumnstoreIndexing | 92 | dynamic\_sql | dynamic\_sql, try\_catch |  |
| Application.Configuration\_ApplyFullTextIndexing | 188 | dynamic\_sql | dynamic\_sql |  |
| Application.Configuration\_ApplyPartitioning | 225 | dynamic\_sql | dynamic\_sql |  |
| Application.Configuration\_ApplyRowLevelSecurity | 53 | dynamic\_sql | dynamic\_sql, try\_catch |  |
| Application.Configuration\_DisableInMemory | 475 | dynamic\_sql | dynamic\_sql, try\_catch |  |
| Application.Configuration\_EnableInMemory | 491 | dynamic\_sql | dynamic\_sql, try\_catch |  |
| Application.Configuration\_RemoveAuditing | 49 | dynamic\_sql | dynamic\_sql, try\_catch |  |
| Application.Configuration\_RemoveColumnstoreIndexing | 89 | dynamic\_sql | dynamic\_sql, try\_catch |  |
| Application.Configuration\_RemoveRowLevelSecurity | 23 | dynamic\_sql | dynamic\_sql, try\_catch |  |
| Application.CreateRoleIfNonexistent | 23 | dynamic\_sql | dynamic\_sql, try\_catch |  |
| Sequences.ReseedSequenceBeyondTableValues | 32 | dynamic\_sql | dynamic\_sql, temp\_table |  |
| DataLoadSimulation.GetBuyingGroupDomain | 78 | no\_outputs |  |  |
| DataLoadSimulation.ActivateWebsiteLogons | 47 | random | random, while\_loop | top\_order\_by |
| DataLoadSimulation.AddCustomers | 162 | random | calls\_procedure, random, while\_loop | top\_order\_by |
| DataLoadSimulation.ChangePasswords | 44 | random | random, while\_loop | top\_order\_by |
| DataLoadSimulation.DailyProcessToCreateHistory | 452 | random | calls\_procedure, random, try\_catch, while\_loop |  |
| DataLoadSimulation.GetBogativePostalCode | 44 | random | random |  |
| DataLoadSimulation.GetFicticiousName | 44 | random | random | top\_order\_by |
| DataLoadSimulation.GetRandomBuyingGroup | 27 | random | random | top\_order\_by |
| DataLoadSimulation.GetRandomCity | 44 | random | random, while\_loop | top\_order\_by |
| DataLoadSimulation.GetRandomCustomer | 32 | random | random | top\_order\_by |
| DataLoadSimulation.GetRandomCustomerCategory | 31 | random | random | top\_order\_by |
| DataLoadSimulation.GetRandomDeliveryMethod | 25 | random | random | top\_order\_by |
| DataLoadSimulation.GetRandomEmployeePerson | 28 | random | random | top\_order\_by |
| DataLoadSimulation.GetRandomPaymentDays | 33 | random | random |  |
| DataLoadSimulation.GetRandomSalesPersonID | 28 | random | random | top\_order\_by |
| DataLoadSimulation.GetRandomSecondaryAddress | 56 | random | random, table\_variable | top\_order\_by |
| DataLoadSimulation.GetRandomStockItemToAdjust | 28 | random | random | top\_order\_by |
| DataLoadSimulation.GetRandomStreet | 33 | random | calls\_procedure, random |  |
| DataLoadSimulation.GetRandomStreetName | 87 | random | random, table\_variable | top\_order\_by |
| DataLoadSimulation.GetRandomStreetSuffix | 41 | random | random, table\_variable | top\_order\_by |
| DataLoadSimulation.MakeTemporalChanges | 149 | random | random, while\_loop | top\_order\_by |
| DataLoadSimulation.PaySuppliers | 57 | random | random, table\_variable | top\_order\_by |
| DataLoadSimulation.PopulateColdRoomTemperatures\_temp | 39 | random | random, while\_loop |  |
| DataLoadSimulation.ReceivePurchaseOrders | 102 | random | cursor, fetch\_status, random, while\_loop | top\_order\_by |
| DataLoadSimulation.RecordDeliveryVanTemperatures | 70 | random | random, while\_loop |  |
| DataLoadSimulation.UpdateCustomFields | 238 | random | cursor, fetch\_status, json, random, table\_variable, while\_loop | top\_order\_by |
| Integration.GetCityUpdates | 179 | result\_set | cursor, fetch\_status, temp\_table, while\_loop | result\_set |
| Integration.GetCustomerUpdates | 194 | result\_set | cursor, fetch\_status, temp\_table, while\_loop | result\_set |
| Integration.GetEmployeeUpdates | 84 | result\_set | cursor, fetch\_status, temp\_table, while\_loop | result\_set |
| Integration.GetMovementUpdates | 25 | result\_set |  | result\_set |
| Integration.GetOrderUpdates | 40 | result\_set |  | result\_set |
| Integration.GetPaymentMethodUpdates | 76 | result\_set | cursor, fetch\_status, temp\_table, while\_loop | result\_set |
| Integration.GetPurchaseUpdates | 32 | result\_set |  | result\_set |
| Integration.GetSaleUpdates | 45 | result\_set |  | result\_set |
| Integration.GetStockHoldingUpdates | 18 | result\_set |  | result\_set |
| Integration.GetStockItemUpdates | 110 | result\_set | cursor, fetch\_status, temp\_table, while\_loop | result\_set |
| Integration.GetSupplierUpdates | 133 | result\_set | cursor, fetch\_status, temp\_table, while\_loop | result\_set |
| Integration.GetTransactionTypeUpdates | 76 | result\_set | cursor, fetch\_status, temp\_table, while\_loop | result\_set |
| Integration.GetTransactionUpdates | 56 | result\_set |  | result\_set |
| WebApi.Login | 8 | result\_set | json | result\_set |
| WebApi.SearchForStockItems | 39 | result\_set | json | result\_set |
| Website.SearchForCustomers | 22 | result\_set | json | result\_set, top\_order\_by |
| Website.SearchForPeople | 26 | result\_set | json | result\_set |
| Website.SearchForStockItems | 13 | result\_set | json | result\_set, top\_order\_by |
| Website.SearchForStockItemsByTags | 13 | result\_set | json | result\_set, top\_order\_by |
| Website.SearchForSuppliers | 21 | result\_set | json | result\_set, top\_order\_by |
